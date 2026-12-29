def tick(state, out):
    out.n = 0
    for e in state.entities:
        if e.hit:
            out.n += 1
    return out
