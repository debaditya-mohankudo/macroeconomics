# Uncertainty range around the AI-capex BP verdicts: edge weights drawn from ranges,
# evidence soft instead of clamped. Read-only: writes no snapshot, changes no model file.
# Usage (repo root): julia -t auto --project=@turing scripts/julia/ai_capex_uncertainty.jl [draws=2000] [spread=0.5]
#
# Model as scripts/factor_graph.py (sigmoid CPDs, damped loopy BP), except
#   weight_e = tier weight * Uniform(1-spread, 1+spread), independently per edge
#   evidence = likelihood c for the judged state, 1-c against; c = 0.9 where the
#   evidence file's reason rests on a primary source, else 0.7 (PRIMARY below).
using JSON, Random, Statistics, Printf

const WEIGHT = Dict("high" => 2.0, "medium" => 1.2, "low" => 0.6)
const C_PRIMARY, C_OTHER = 0.9, 0.7
const PRIMARY = Set(["circular_ai_financing", "fed_funds_rate", "us_treasury_yields",
    "nvidia_datacenter_revenue", "hyperscaler_free_cash_flow", "hyperscaler_capex"])
const GRAPHS = [("cycle", "ontology/ai-capex-cycle-domain.json", "ontology/ai-capex-net-read-evidence.json"),
    ("bubble", "ontology/ai-capex-bubble-domain.json", "ontology/ai-capex-bubble-net-read-evidence.json")]

function load(path, evpath)
    g = JSON.parsefile(path)
    ids = String[n["id"] for n in g["nodes"]]
    idx = Dict(v => i for (i, v) in enumerate(ids))
    edges = [(from=idx[e["from"]], to=idx[e["to"]],
        w=get(WEIGHT, get(e, "confidence", ""), 1.2) * (e["sign"] == "+" ? 1 : -1))
             for e in g["edges"] if get(e, "sign", "") in ("+", "-")]
    ev = Dict{Int,Int}()
    for (k, v) in JSON.parsefile(evpath)["evidence"]
        haskey(idx, k) || error("evidence node not in graph: $k")
        ev[idx[k]] = Int(v["state"])
    end
    target = idx[first(n["id"] for n in g["nodes"] if get(n, "category", "") == "outcome")]
    ids, edges, ev, target
end

# factor = (scope, flat table), first scope var slowest
function factors(n, edges, mult, ev, conf)
    fs = Tuple{Vector{Int},Vector{Float64}}[]
    for v in 1:n
        es = [i for i in eachindex(edges) if edges[i].to == v]
        if isempty(es)
            push!(fs, ([v], [0.5, 0.5]))
            continue
        end
        k = length(es)
        w = [edges[i].w * mult[i] for i in es]
        p1 = map(0:2^k-1) do m
            s = sum(w[j] * (2 * ((m >> (k - j)) & 1) - 1) for j in 1:k)
            1 / (1 + exp(-s / sqrt(k)))
        end
        push!(fs, ([v; [edges[i].from for i in es]], [1 .- p1; p1]))
    end
    for v in sort!(collect(keys(ev)))
        c = conf(v)
        push!(fs, ([v], ev[v] == 1 ? [1 - c, c] : [c, 1 - c]))
    end
    fs
end

# Message to scope position j: sum the other variables out one at a time, O(2^k) per
# message (some factors have 17 parents, so row-by-row enumeration is unusable).
function message(tab, m, j, buf)
    k = length(m)
    copyto!(buf, tab)
    len = length(tab)
    for q in k:-1:j+1                 # fastest-moving variables after j
        a, b = m[q][1], m[q][2]
        len >>= 1
        @inbounds for i in 1:len
            buf[i] = a * buf[2i-1] + b * buf[2i]
        end
    end
    for q in 1:j-1                    # slowest-moving variables before j
        a, b = m[q][1], m[q][2]
        len >>= 1
        @inbounds @simd for i in 1:len
            buf[i] = a * buf[i] + b * buf[i+len]
        end
    end
    buf[1], buf[2]
end

function bp(nv, fs; iters=200, damp=0.5, tol=1e-7)
    f2v = [[[0.5, 0.5] for _ in sc] for (sc, _) in fs]
    v2f = deepcopy(f2v)
    nbr = [Tuple{Int,Int}[] for _ in 1:nv]
    for (fi, (sc, _)) in enumerate(fs), (j, v) in enumerate(sc)
        push!(nbr[v], (fi, j))
    end
    delta = Inf
    buf = zeros(maximum(length(t) for (_, t) in fs))
    for _ in 1:iters
        delta = 0.0
        for (fi, (sc, tab)) in enumerate(fs), j in eachindex(sc)
            a, b = message(tab, v2f[fi], j, buf)
            old = f2v[fi][j]
            x = damp * old[1] + (1 - damp) * a / (a + b)
            y = damp * old[2] + (1 - damp) * b / (a + b)
            delta = max(delta, abs(x - old[1]), abs(y - old[2]))
            old[1], old[2] = x, y
        end
        for v in 1:nv, (fi, j) in nbr[v]
            a, b = 1.0, 1.0
            for (g, q) in nbr[v]
                (g, q) == (fi, j) && continue
                a *= f2v[g][q][1]
                b *= f2v[g][q][2]
            end
            v2f[fi][j][1], v2f[fi][j][2] = a / (a + b), b / (a + b)
        end
        delta < tol && break
    end
    p = map(1:nv) do v
        a = prod((f2v[f][j][1] for (f, j) in nbr[v]); init=1.0)
        b = prod((f2v[f][j][2] for (f, j) in nbr[v]); init=1.0)
        b / (a + b)
    end
    p, delta < tol
end

ranks(x) = invperm(sortperm(x))

function run(name, path, evpath, draws, spread)
    ids, edges, ev, t = load(path, evpath)
    n, ne = length(ids), length(edges)
    hard(v) = 1 - 1e-9
    soft(v) = ids[v] in PRIMARY ? C_PRIMARY : C_OTHER
    solve(mult, e, conf) = (r = bp(n, factors(n, edges, mult, e, conf)); (r[1][t], r[2]))
    point = solve(ones(ne), ev, hard)[1]
    softpoint = solve(ones(ne), ev, soft)[1]

    @printf("\n=== %s: P(%s HIGH) | %d edges, %d evidence (%d primary)\n", name, ids[t], ne, length(ev),
        count(v -> ids[v] in PRIMARY, keys(ev)))
    @printf("point, hard evidence  %.3f\npoint, soft evidence  %.3f\n", point, softpoint)

    rng = MersenneTwister(0)
    M = 1 .+ spread .* (2 .* rand(rng, ne, draws) .- 1)
    both = Float64[]
    for (label, conf) in (("weights only", hard), ("weights + soft", soft))
        res = Vector{Tuple{Float64,Bool}}(undef, draws)
        Threads.@threads for d in 1:draws
            res[d] = solve(M[:, d], ev, conf)
        end
        p = first.(res)
        q = quantile(p, [0.05, 0.5, 0.95])
        @printf("%-15s median %.3f  90%% range %.3f-%.3f  min %.3f max %.3f  P>0.5 in %.1f%% of draws  unconverged %d\n",
            label, q[2], q[1], q[3], minimum(p), maximum(p), 100 * mean(p .> 0.5), count(!, last.(res)))
        both = p
    end

    println("edges whose weight moves the result most (rank correlation, weights + soft):")
    rp = ranks(both)
    rho = [cor(ranks(M[i, :]), rp) for i in 1:ne]
    for i in sortperm(abs.(rho), rev=true)[1:6]
        @printf("  %+.2f  %s -> %s\n", rho[i], ids[edges[i].from], ids[edges[i].to])
    end

    println("judgments whose flip moves the point result most (hard evidence):")
    flips = map(collect(keys(ev))) do v
        e = copy(ev)
        e[v] = 1 - e[v]
        (v, solve(ones(ne), e, hard)[1])
    end
    sort!(flips, by=f -> (-abs(f[2] - point), ids[f[1]]))
    for (v, p) in flips[1:6]
        @printf("  %-36s %d->%d  %.3f (%+.3f)  %s\n", ids[v], ev[v], 1 - ev[v], p, p - point,
            ids[v] in PRIMARY ? "primary" : "press/judgment")
    end
end

draws = length(ARGS) >= 1 ? parse(Int, ARGS[1]) : 2000
spread = length(ARGS) >= 2 ? parse(Float64, ARGS[2]) : 0.5
println("draws $draws, weight spread ±$(spread), evidence confidence $C_PRIMARY primary / $C_OTHER other")
foreach(g -> (run(g..., draws, spread); flush(stdout)), GRAPHS)
