# Posterior over a `factor_graph.py build -o` export, sampled with Turing.jl.
#   uv run python scripts/factor_graph.py build --file ontology/fed-rate-hike-signal-domain.json -o /tmp/f.json
#   julia --project=@turing scripts/julia/fed_turing.jl /tmp/f.json us_inflation=1 us_jobs_data=1 [--target NODE] [--chains 4] [--iters 20000]
# The factor product is an unnormalised measure (graph has cycles), so the 
# "posterior" is the Gibbs/MH marginal of that measure, the same target as
# factor_graph.py infer/check. The interval is across independent chains.
using Turing, JSON, Statistics, Random

lg(t) = t isa AbstractVector && !(t[1] isa AbstractVector) ? log.(Float64.(t)) : [lg(x) for x in t]
look(t, idx) = foldl((a, i) -> a[i + 1], idx; init = t)

function parse_args(argv)
    path = argv[1]; ev = Dict{String,Int}(); target = nothing; chains = 4; iters = 20000
    i = 2
    while i <= length(argv)
        a = argv[i]
        if a == "--target"; target = argv[i += 1]
        elseif a == "--chains"; chains = parse(Int, argv[i += 1])
        elseif a == "--iters"; iters = parse(Int, argv[i += 1])
        else k, v = split(a, "="); ev[String(k)] = parse(Int, v) end
        i += 1
    end
    path, ev, target, chains, iters
end

path, ev, target, chains, iters = parse_args(ARGS)
g = JSON.parse(read(path, String))
vars = String.(g["variables"]); n = length(vars)
pos = Dict(v => i for (i, v) in enumerate(vars))
target = something(target, vars[1])   # first node is the outcome in the fed graph
for k in keys(ev); haskey(pos, k) || error("unknown node $k"); end
facs = [(idx = [pos[String(s)] for s in f["scope"]], t = lg(f["table"])) for f in g["factors"]]

@model function fg(facs, free, ev_idx, ev_val, n)
    x = Vector{Int}(undef, length(free))
    for j in eachindex(x); x[j] ~ Bernoulli(0.5); end
    xs = zeros(Int, n)
    xs[free] .= x
    for (i, v) in zip(ev_idx, ev_val); xs[i] = v; end
    for f in facs
        Turing.@addlogprob! look(f.t, xs[f.idx])
    end
end

free = [i for i in 1:n if !haskey(ev, vars[i])]
ev_idx = [pos[k] for k in keys(ev)]; ev_val = collect(values(ev))
m = fg(facs, free, ev_idx, ev_val, n)
sampler = Gibbs((@varname(x[j]) => MH() for j in 1:length(free))...)
ti = findfirst(==(pos[target]), free)
ests = Float64[]
t0 = time()
for c in 1:chains
    Random.seed!(c)
    ch = sample(m, sampler, iters; progress = false)
    push!(ests, isnothing(ti) ? Float64(ev[target]) : mean(Float64.(vec(ch[@varname(x[ti])]))[iters ÷ 4 + 1:end]))  # drop 25% warmup
end
println("target=$target evidence=$ev")
println("P(HIGH) per chain: ", round.(ests; digits = 3))
println("mean=$(round(mean(ests); digits=3))  range=[$(round(minimum(ests); digits=3)), $(round(maximum(ests); digits=3))]  chains=$chains iters=$iters  ($(round(time()-t0; digits=1))s)")
