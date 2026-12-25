"""Draw one Normal and one AFib window from held-out records, with the model's verdict (docs/examples.png)."""
from __future__ import annotations

import matplotlib
import numpy as np

from cardiosense.config import PROJECT_ROOT, TARGET_FS
from cardiosense.data import windows_from_record
from cardiosense.predict import predict_ecg
from cardiosense.signal_utils import detect_r_peaks

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

fig, axes = plt.subplots(2, 1, figsize=(10, 4.6), sharex=True)
for ax, label, colour in zip(axes, (0, 1), ("#2563eb", "#dc2626")):
    X, y = windows_from_record("afib", "08455")
    ecg = X[y == label][10]
    out, peaks = predict_ecg(ecg), detect_r_peaks(ecg)
    t = np.arange(len(ecg)) / TARGET_FS
    ax.plot(t, ecg, lw=1, color=colour)
    ax.plot(t[peaks], ecg[peaks], "o", ms=4, color="#111827")
    rhythm = "Normal" if label == 0 else "Atrial fibrillation"
    ax.set_title(f"Annotated: {rhythm}   |   Model: {out['raw_label']} ({out['confidence']:.0%})", loc="left", fontsize=10)
    ax.set_yticks([])
    ax.spines[["top", "right", "left"]].set_visible(False)
axes[-1].set_xlabel("seconds")
fig.tight_layout()
fig.savefig(PROJECT_ROOT / "docs" / "examples.png", dpi=150)
