"""Shared Cycles settings for in-memory comparisons and production renders."""

MIN_SAMPLES = 16
MEDIUM_CAP = 64


def check_sampling(spec):
    """Validate both live settings and saved test records. Zero layer overrides inherit."""
    cap = spec["samples"]
    if cap < MIN_SAMPLES:
        raise ValueError(f"Production needs at least {MIN_SAMPLES} samples, got {cap}. Use preview.py for drafts.")
    minimum = spec["min_samples"] if spec["adaptive"] else MIN_SAMPLES
    if not MIN_SAMPLES <= minimum <= cap:
        raise ValueError(f"Set explicit adaptive minimum in [{MIN_SAMPLES}, {cap}], got {minimum}.")
    for name, override in spec["layer_samples"].items():
        if override != 0 and override < minimum:
            raise ValueError(f"Layer {name!r} has {override} samples. Inherit or use at least {minimum}.")
    if spec.get("time_limit", 0) > 0 or spec.get("sample_subset", False):
        raise ValueError("Remove the render time cap and sample subset for production.")


def require_sampling(scene):
    """Call on every evaluated production frame, including custom render loops."""
    c = scene.cycles
    spec = dict(samples=c.samples, adaptive=c.use_adaptive_sampling,
                min_samples=c.adaptive_min_samples, threshold=c.adaptive_threshold,
                layer_samples={layer.name: layer.samples for layer in scene.view_layers if layer.use},
                time_limit=getattr(c, "time_limit", 0), sample_subset=getattr(c, "use_sample_subset", False))
    check_sampling(spec)
    return spec


def add_profile(parser):
    parser.add_argument("--quality", choices=("auto", "medium", "scene"), default="auto",
                        help=f"Auto preserves stronger settings. Medium uses adaptive {MEDIUM_CAP}/{MIN_SAMPLES}/0.09. Scene validates without changes.")


def apply_profile(scene, quality):
    c = scene.cycles
    if quality == "auto":
        # A factory scene can have a huge cap with an unspecified (zero) minimum.
        # Preserve deliberately configured profiles, not that unbounded default.
        custom = (not c.use_adaptive_sampling and c.samples >= MIN_SAMPLES
                  or c.use_adaptive_sampling and (c.adaptive_min_samples >= MIN_SAMPLES
                                                  or c.adaptive_min_samples > 0 and c.samples > MEDIUM_CAP)
                  or any(l.use and l.samples > MEDIUM_CAP for l in scene.view_layers))
        quality = "scene" if custom else "medium"
    if quality == "scene":
        require_sampling(scene)
        return quality
    if quality != "medium":
        raise ValueError(f"Unknown production quality: {quality}")
    c.use_adaptive_sampling = True
    c.samples = MEDIUM_CAP
    c.adaptive_min_samples = MIN_SAMPLES
    c.adaptive_threshold = 0.09
    for layer in scene.view_layers:
        if layer.use and layer.samples:
            layer.samples = 0  # Inherit the same scene cap on all active layers.
    require_sampling(scene)
    return quality


def render_span(first, last, span):
    lo, hi = span if span is not None else (first, last)
    if not first <= lo <= hi <= last:
        raise ValueError("Choose an inclusive production span inside the project timeline.")
    return lo, hi


def test_range(first, last, span, start, count):
    lo, hi = render_span(first, last, span)
    begin = min(lo, last - count + 1) if start is None else start
    end = begin + count - 1
    if count < 90 or not first <= begin <= end <= last:
        raise ValueError("Choose at least 90 consecutive native frames inside the timeline.")
    if not (lo <= begin <= end <= hi or begin <= lo <= hi <= end):
        raise ValueError("Test inside the repair span, or cover it in full for a short repair.")
    return range(begin, end + 1)
