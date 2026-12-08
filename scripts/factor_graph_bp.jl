# Loopy sum-product BP in Julia over a factor graph exported by
#   uv run python scripts/factor_graph.py build --file <graph> -o fg.json
# Usage: julia --project=@turing scripts/factor_graph_bp.jl fg.json evidence.json [target]
# evidence.json: the repo's *-net-read-evidence.json ({"evidence": {node: {"state": 0|1}}}).
# Same model as factor_graph.py (damping 0.5, 200 iters, tol 1e-7); tables are the 4-dp rounded export.
using JSON

function flatten!(out::Vector{Float64}, t)
    t isa Real ? push!(out, Float64(t)) : foreach(x -> flatten!(out, x), t)
    out
end

function load(path, evpath)
    g = JSON.parsefile(path)
    vars = String.(g["variables"]); idx = Dict(v => i for (i, v) in enumerate(vars))
    ev = Dict{String,Int}(k => Int(v["state"]) for (k, v) in JSON.parsefile(evpath)["evidence"])
    fs = Tuple{Vector{Int},Vector{Float64}}[]   # scope idx, row-major flat table (first scope var slowest)
    for f in g["factors"]
        push!(fs, ([idx[s] for s in f["scope"]], flatten!(Float64[], f["table"])))
    end
    for (k, s) in ev   # clamp
        haskey(idx, k) || (println("WARN evidence node not in graph: $k"); continue)
        push!(fs, ([idx[k]], s == 1 ? [0.0, 1.0] : [1.0, 0.0]))
    end
    vars, fs, ev
end

# state of scope position j for flat row-major index n (0-based), k vars
bit(n, j, k) = (n >> (k - j)) & 1 + 1

function bp(nv, fs; iters=200, damp=0.5, tol=1e-7)
    nf = length(fs)
    v2f = [fill(0.5, 2) for _ in 1:nf, _ in 1:nv]       # message var->factor (indexed [f, v])
    f2v = [fill(0.5, 2) for _ in 1:nf, _ in 1:nv]
    nbr = [Int[] for _ in 1:nv]
    for (fi, (sc, _)) in enumerate(fs), v in sc; push!(nbr[v], fi); end
    delta = 0.0; it = 0
    for outer it in 1:iters
        delta = 0.0
        for (fi, (sc, tab)) in enumerate(fs), v in sc
            k = length(sc); msg = zeros(2)
            for n in 0:(2^k - 1)
                p = tab[n+1]
                for (j, u) in enumerate(sc); u == v && continue; p *= v2f[fi, u][bit(n, j, k)]; end
                msg[bit(n, findfirst(==(v), sc), k)] += p
            end
            msg ./= sum(msg)
            new = damp .* f2v[fi, v] .+ (1 - damp) .* msg
            delta = max(delta, maximum(abs.(new .- f2v[fi, v]))); f2v[fi, v] = new
        end
        for v in 1:nv, fi in nbr[v]
            m = ones(2); for g in nbr[v]; g == fi && continue; m .*= f2v[g, v]; end
            v2f[fi, v] = m ./ sum(m)
        end
        delta < tol && break
    end
    marg = map(1:nv) do v
        m = ones(2); for fi in nbr[v]; m .*= f2v[fi, v]; end; m ./ sum(m)
    end
    marg, it, delta
end

vars, fs, ev = load(ARGS[1], ARGS[2])
marg, it, delta = bp(length(vars), fs)
p1 = [m[2] for m in marg]
println("BP (Julia): $it iters, residual $(round(delta, sigdigits=2)), $(length(ev)) evidence nodes")
target = length(ARGS) >= 3 ? ARGS[3] : vars[1]
println("P($target HIGH) = $(round(p1[findfirst(==(target), vars)], digits=3))")
order = sortperm(abs.(p1 .- 0.5), rev=true)
for i in order[1:8]; println(rpad(vars[i], 36), round(p1[i], digits=3)); end
