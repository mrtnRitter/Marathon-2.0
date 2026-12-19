"""Pure audio filter and codec planning for transcode profiles."""

# IMPORTS
from collections.abc import Mapping, Sequence
from typing import Any


# STATIC
_LAYOUTS = {
    "mono": ("FC",),
    "1.0": ("FC",),
    "stereo": ("FL", "FR"),
    "2.1": ("FL", "FR", "LFE"),
    "3.0": ("FL", "FR", "FC"),
    "3.0(back)": ("FL", "FR", "BC"),
    "4.0": ("FL", "FR", "FC", "BC"),
    "quad": ("FL", "FR", "BL", "BR"),
    "quad(side)": ("FL", "FR", "SL", "SR"),
    "5.0": ("FL", "FR", "FC", "BL", "BR"),
    "5.0(side)": ("FL", "FR", "FC", "SL", "SR"),
    "5.1": ("FL", "FR", "FC", "LFE", "BL", "BR"),
    "5.1(side)": ("FL", "FR", "FC", "LFE", "SL", "SR"),
    "6.1": ("FL", "FR", "FC", "LFE", "BC", "SL", "SR"),
    "7.1": ("FL", "FR", "FC", "LFE", "BL", "BR", "SL", "SR"),
}
_LEFT = {"BL", "SL", "FLC", "TFL", "TBL"}
_RIGHT = {"BR", "SR", "FRC", "TFR", "TBR"}
_ZERO = {"LFE", "LFE2"}


# FUNC
def _layout_channels(channels: int, layout: str | None) -> tuple[str, ...]:
    names = _LAYOUTS.get(layout.casefold()) if layout else None
    if names is None and layout and "+" in layout:
        names = tuple(part.strip().upper() for part in layout.split("+"))
    if names is None or len(names) != channels:
        if channels == 1:
            return ("FC",)
        if channels == 2:
            return ("FL", "FR")
        return ("FC",) * channels
    return names


def downmix_gains(streams: Sequence[tuple[int, str | None]]) -> list[tuple[float, float]]:
    """Return normalized left/right gains for source channels in stream order."""
    stream_values = list(streams)
    total_channels = sum(max(0, channels) for channels, _ in stream_values)
    if total_channels == 1:
        return [(1.0, 1.0)]
    if len(stream_values) > 1 and all(channels == 1 for channels, _ in stream_values):
        gains = [(1.0, 0.0) if index % 2 == 0 else (0.0, 1.0) for index in range(len(stream_values))]
        if len(stream_values) % 2:
            gains[-1] = (0.7071, 0.7071)
    else:
        channels_in_order = [name for count, layout in stream_values for name in _layout_channels(count, layout)]
        gains = []
        for name in channels_in_order:
            if name == "FL":
                gains.append((1.0, 0.0))
            elif name == "FR":
                gains.append((0.0, 1.0))
            elif name in _ZERO:
                gains.append((0.0, 0.0))
            elif name in _LEFT:
                gains.append((0.7071, 0.0))
            elif name in _RIGHT:
                gains.append((0.0, 0.7071))
            else:
                gains.append((0.7071, 0.7071))
    peak = max(sum(left for left, _ in gains), sum(right for _, right in gains))
    if peak > 1:
        gains = [(left / peak, right / peak) for left, right in gains]
    return [(round(left, 4), round(right, 4)) for left, right in gains]


def pan_filter(gains: Sequence[tuple[float, float]]) -> str:
    """Build the stereo pan filter for gains in source channel order."""
    sides = []
    for side, position in (("c0", 0), ("c1", 1)):
        terms = [f"{round(gain, 4):g}*c{index}" for index, pair in enumerate(gains) if (gain := pair[position]) != 0]
        sides.append(f"{side}=" + "+".join(terms or ["0"]))
    return "pan=stereo|" + "|".join(sides)


def _channel_map(start: int, count: int, available: int) -> str:
    layout = {1: "mono", 2: "stereo"}.get(count, f"{count}C")
    terms = [f"c{i}=" + (f"c{channel}" if channel < available else "0*c0")
             for i, channel in enumerate(range(start, start + count))]
    return f"pan={layout}|" + "|".join(terms)


def _audio(profile: Mapping[str, Any]) -> Mapping[str, Any]:
    return profile.get("audio") or {}


def audio_plan(
    streams: Sequence[tuple[int, str | None]], profiles: Sequence[Mapping[str, Any]], duration_s: float,
) -> tuple[list[str], list[list[str]]]:
    """Plan ffmpeg audio filter parts and map labels per output in track order."""
    graph: list[str] = []
    maps: list[list[str]] = [[] for _ in profiles]
    enabled = [(i, audio) for i, profile in enumerate(profiles) if (audio := _audio(profile)).get("enabled")]
    if not enabled:
        return graph, maps

    sources = [f"[0:a:{i}]" for i in range(len(streams))]
    split_sources = len(enabled) > 1
    if split_sources:
        for i, source in enumerate(sources):
            labels = "".join(f"[asrc{output}_{i}]" for output, _ in enabled)
            graph.append(f"{source}asplit={len(enabled)}{labels}")

    available = sum(channels for channels, _ in streams)
    for output, audio in enabled:
        rate = audio.get("sample_rate", "48000")
        inputs = []
        for i, (channels, _) in enumerate(streams):
            source = f"[asrc{output}_{i}]" if split_sources else sources[i]
            filters = f"aresample={rate}"
            if len(streams) > 1:
                # Unnamed layouts prevent amerge from reordering disjoint speaker layouts.
                channels_map = "|".join(f"c{c}=c{c}" for c in range(channels))
                filters += f",pan={channels}C|{channels_map}"
            label = f"[ares{output}_{i}]"
            graph.append(f"{source}{filters}{label}")
            inputs.append(label)

        base = f"[abase{output}]"
        if not inputs:
            graph.append(f"anullsrc=r={rate}:cl=mono,atrim=duration={duration_s:.6f}{base}")
        elif len(inputs) == 1:
            base = inputs[0]
        else:
            graph.append("".join(inputs) + f"amerge=inputs={len(inputs)}{base}")

        channels = 1 if audio.get("layout", "Stereo") == "Mono" else 2
        tracks = int(audio.get("tracks", 1))
        if channels == 2 and audio.get("mix") == "Mischung zu Stereo":
            pans = [pan_filter(downmix_gains(streams)) if streams else _channel_map(0, 2, 0)]
        elif profiles[output].get("container") == "WAV":
            pans = [_channel_map(0, tracks * channels, available)]
        else:
            pans = [_channel_map(track * channels, channels, available) for track in range(tracks)]

        track_inputs = [base]
        if len(pans) > 1:
            track_inputs = [f"[atrack{output}_{i}]" for i in range(len(pans))]
            graph.append(f"{base}asplit={len(pans)}" + "".join(track_inputs))
        for i, (source, pan) in enumerate(zip(track_inputs, pans)):
            label = f"[a{output}_{i}]"
            graph.append(f"{source}{pan}{label}")
            maps[output].append(label)
    return graph, maps


def audio_args(profile: Mapping[str, Any]) -> list[str]:
    """Build the output audio codec and sample rate arguments, or disable audio."""
    audio = _audio(profile)
    if not audio.get("enabled"):
        return ["-an"]
    if audio.get("codec") == "PCM":
        codec = "pcm_s16le" if audio.get("bit_depth") == "16 Bit" else "pcm_s24le"
        args = ["-c:a", codec]
    else:
        bitrate = str(audio.get("bitrate", "320"))
        if not bitrate.endswith(("k", "M")):
            bitrate = f"{float(bitrate.replace(',', '.')):g}k"
        args = ["-c:a", "aac", "-b:a", bitrate]
    return args + ["-ar", str(audio.get("sample_rate", "48000"))]
