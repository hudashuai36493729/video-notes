from __future__ import annotations

from video_notes.models import Segment, Transcript
from video_notes.notes.chunker import condense, fmt_ts, plan_chunks


def make_transcript(count: int = 60, seg_len: int = 10, text_len: int = 40) -> Transcript:
    segments = [
        Segment(start=i * seg_len, end=(i + 1) * seg_len, text="知" * text_len)
        for i in range(count)
    ]
    return Transcript(duration=count * seg_len, segments=segments)


def test_fmt_ts():
    assert fmt_ts(0) == "00:00"
    assert fmt_ts(65) == "01:05"
    assert fmt_ts(3725) == "1:02:05"


def test_plan_chunks_covers_all_time():
    transcript = make_transcript()
    chunks = plan_chunks(transcript, chunk_chars=400, overlap=50)
    assert len(chunks) > 1
    assert chunks[0].start == 0
    assert chunks[-1].end == transcript.duration
    for previous, current in zip(chunks, chunks[1:]):
        assert current.start <= previous.end + 1e-6


def test_plan_chunks_respects_overlap():
    transcript = make_transcript()
    chunks = plan_chunks(transcript, chunk_chars=400, overlap=100)
    assert chunks[1].start <= chunks[0].end


def test_plan_chunks_empty():
    assert plan_chunks(Transcript()) == []


def test_chunk_lines_have_timestamps():
    transcript = make_transcript(count=5, text_len=100)
    chunk = plan_chunks(transcript, chunk_chars=10_000)[0]
    lines = chunk.lines(max_chars=120)
    assert all(line.startswith("[") for line in lines)


def test_condense_truncates():
    transcript = make_transcript()
    chunks = plan_chunks(transcript, chunk_chars=200)
    text = condense(chunks, max_chars=500)
    assert len(text) <= 700


def test_long_segment_is_split():
    transcript = Transcript(
        duration=600,
        segments=[Segment(start=0, end=600, text="长" * 15000)],
    )
    chunks = plan_chunks(transcript, chunk_chars=6000, overlap=500)
    assert len(chunks) > 1
    assert all(len(seg.text) <= 3000 for chunk in chunks for seg in chunk.segments)
    assert chunks[0].start == 0
    assert chunks[-1].end == 600
