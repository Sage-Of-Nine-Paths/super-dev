def tick(state):
    hits = [e for e in state.entities if e.hit]
    return {"n": len(hits)}
