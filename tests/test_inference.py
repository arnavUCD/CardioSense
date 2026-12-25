"""Checks that run without the MIT-BIH download: signal maths, model shape, and the output contract."""
import numpy as np
import pytest
import torch

from cardiosense.config import TARGET_FS, WINDOW_SAMPLES
from cardiosense.model import ECGCNN
from cardiosense.predict import predict_ecg
from cardiosense.signal_utils import detect_r_peaks, heart_rate_bpm, hrv_stats, resample_to_target, rr_intervals_ms
from cardiosense.stream import ECGStream


def synthetic_ecg(bpm=72, seconds=20, fs=TARGET_FS):
    """Narrow Gaussian beats on a flat baseline: enough to test timing, not diagnosis."""
    t = np.arange(seconds * fs) / fs
    beats = np.arange(0.5, seconds, 60 / bpm)
    signal = sum(np.exp(-((t - b) ** 2) / (2 * 0.012**2)) for b in beats)
    return (signal + np.random.default_rng(0).normal(0, 0.01, t.size)).astype(np.float32)


@pytest.mark.parametrize("bpm", [50, 72, 120])
def test_r_peaks_give_the_right_heart_rate(bpm):
    peaks = detect_r_peaks(synthetic_ecg(bpm))
    assert heart_rate_bpm(rr_intervals_ms(peaks)) == pytest.approx(bpm, abs=2)


def test_hrv_is_zero_for_a_perfectly_regular_rhythm():
    assert hrv_stats(np.full(20, 800.0)) == {"rmssd": 0.0, "sdnn": 0.0, "pnn50": 0.0, "mean_rr_ms": 800.0}


def test_resampling_keeps_duration():
    assert len(resample_to_target(np.zeros(3600, dtype=np.float32), fs=360)) == 2500


def test_model_returns_two_logits_per_window():
    assert ECGCNN().eval()(torch.zeros(3, WINDOW_SAMPLES)).shape == (3, 2)


def test_prediction_contract():
    out = predict_ecg(synthetic_ecg())
    assert out["label"] in {"Normal", "Arrhythmia", "Uncertain"}
    assert sum(out["probabilities"].values()) == pytest.approx(1, abs=1e-3)
    assert out["n_windows"] == 3


def test_flat_signal_is_uncertain():
    out = predict_ecg(np.zeros(WINDOW_SAMPLES, dtype=np.float32))
    assert out["label"] == "Uncertain"
    assert "flat_signal" in out["quality"]["reasons"]


def test_stream_waits_for_a_full_window():
    stream, ecg = ECGStream(), synthetic_ecg(seconds=10)
    assert stream.push(ecg[: WINDOW_SAMPLES // 2]) is None
    assert stream.push(ecg[WINDOW_SAMPLES // 2 :]) is not None
