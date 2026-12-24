"""Train the CardioSense classifier on the MIT-BIH databases.

    python -m cardiosense.train          # train on every non-test record, score the test records once
    python -m cardiosense.train --cv     # 5-fold cross-validation on the non-test records

Splits are made by patient record, so no record contributes windows to both sides. Design
choices (architecture, augmentation, epoch count) were made with --cv only. The epoch count is
fixed in advance: picking the best epoch by its test score would inflate the result.
"""
from __future__ import annotations

import argparse
import json
import math
from dataclasses import dataclass

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import classification_report, confusion_matrix, f1_score, recall_score, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

from .config import ARTIFACTS_DIR, CLASSES, METRICS_PATH, MODEL_PATH, TARGET_FS, WINDOW_SAMPLES
from .data import build_dataset, list_records, record_split
from .model import ECGCNN, count_parameters


@dataclass
class TrainConfig:
    epochs: int = 15
    batch_size: int = 64
    lr: float = 1e-3
    max_lr: float = 3e-3
    weight_decay: float = 1e-4
    label_smoothing: float = 0.05
    seed: int = 42
    test_frac: float = 0.25


def pick_device() -> torch.device:
    if torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("mps" if torch.backends.mps.is_available() else "cpu")


def augment(x: torch.Tensor) -> torch.Tensor:
    """Vary what differs between patients and electrodes but says nothing about rhythm."""
    batch, length = x.shape
    rand = lambda: torch.rand(batch, 1, device=x.device)  # noqa: E731
    seconds = torch.arange(length, device=x.device) / TARGET_FS

    x = x * (1 + 0.2 * torch.randn(batch, 1, device=x.device))             # gain
    x = x * torch.where(rand() < 0.3, -1.0, 1.0)                           # swapped leads
    x = x + 0.15 * rand() * torch.randn_like(x)                            # muscle noise
    wander = torch.sin(2 * math.pi * ((0.1 + 0.4 * rand()) * seconds + rand()))
    x = x + 0.3 * rand() * wander                                          # breathing
    return torch.roll(x, int(torch.randint(0, length, (1,))), dims=1)      # window position


def fit(X: np.ndarray, y: np.ndarray, cfg: TrainConfig, device: torch.device) -> ECGCNN:
    torch.manual_seed(cfg.seed)
    model = ECGCNN().to(device)
    xs, ys = torch.from_numpy(X), torch.from_numpy(y)
    counts = np.bincount(y, minlength=len(CLASSES))
    weights = torch.tensor(counts.sum() / (len(CLASSES) * counts), dtype=torch.float32, device=device)
    loss_fn = nn.CrossEntropyLoss(weight=weights, label_smoothing=cfg.label_smoothing)
    opt = torch.optim.AdamW(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    steps = len(y) // cfg.batch_size
    schedule = torch.optim.lr_scheduler.OneCycleLR(opt, cfg.max_lr, total_steps=steps * cfg.epochs)

    for epoch in range(1, cfg.epochs + 1):
        model.train()
        order, total = torch.randperm(len(y)), 0.0
        for i in range(steps):
            idx = order[i * cfg.batch_size : (i + 1) * cfg.batch_size]
            loss = loss_fn(model(augment(xs[idx].to(device))), ys[idx].to(device))
            opt.zero_grad()
            loss.backward()
            opt.step()
            schedule.step()
            total += loss.item()
        print(f"  epoch {epoch:2d}/{cfg.epochs}  loss={total / steps:.4f}", flush=True)
    return model.eval()


@torch.inference_mode()
def predict_proba(model: nn.Module, X: np.ndarray, device: torch.device) -> np.ndarray:
    """P(Arrhythmia) for each window."""
    parts = [model(torch.from_numpy(X[i : i + 512]).to(device)) for i in range(0, len(X), 512)]
    return torch.softmax(torch.cat(parts), dim=1)[:, 1].cpu().numpy()


def score(y: np.ndarray, p: np.ndarray) -> dict:
    pred = (p >= 0.5).astype(int)
    recall = recall_score(y, pred, average=None, labels=[0, 1])
    return {
        "accuracy": round(float((pred == y).mean()), 4),
        "macro_f1": round(float(f1_score(y, pred, average="macro")), 4),
        "roc_auc": round(float(roc_auc_score(y, p)), 4),
        "recall_normal": round(float(recall[0]), 4),
        "recall_arrhythmia": round(float(recall[1]), 4),
        "confusion_matrix": confusion_matrix(y, pred, labels=[0, 1]).tolist(),
        "n_windows": int(len(y)),
    }


def cross_validate(X: np.ndarray, y: np.ndarray, records: np.ndarray, cfg: TrainConfig,
                   device: torch.device, folds: int = 5) -> dict:
    p = np.zeros(len(y))
    per_fold = []
    splitter = StratifiedGroupKFold(folds, shuffle=True, random_state=1)
    for k, (train, held_out) in enumerate(splitter.split(X, y, records), 1):
        print(f"fold {k}/{folds}")
        p[held_out] = predict_proba(fit(X[train], y[train], cfg, device), X[held_out], device)
        per_fold.append(score(y[held_out], p[held_out])["macro_f1"])
    return {"folds": folds, "macro_f1_per_fold": per_fold, **score(y, p)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cv", action="store_true")
    args = parser.parse_args()
    cfg, device = TrainConfig(), pick_device()
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

    train_records, test_records = record_split(list_records(), seed=cfg.seed, test_frac=cfg.test_frac)
    X, y, records = build_dataset(train_records, seed=cfg.seed, verbose=False)
    print(f"{len(y):,} training windows, {count_parameters(ECGCNN()):,} parameters, device={device}")
    metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else {}

    if args.cv:
        metrics["cross_validation"] = cross_validate(X, y, records, cfg, device)
        print(json.dumps(metrics["cross_validation"], indent=2))
    else:
        model = fit(X, y, cfg, device)
        X_test, y_test, rec_test = build_dataset(test_records, seed=cfg.seed + 1, verbose=False)
        p = predict_proba(model, X_test, device)
        metrics |= {
            "parameters": count_parameters(model),
            "test": score(y_test, p),
            # Only records that produced usable windows count as train or test records.
            "train_records": sorted(set(records)),
            "test_records": sorted(set(rec_test)),
        }
        print(classification_report(y_test, (p >= 0.5).astype(int), target_names=CLASSES, digits=3))
        torch.save({"model_state": {k: v.cpu() for k, v in model.state_dict().items()},
                    "classes": list(CLASSES), "window_samples": WINDOW_SAMPLES}, MODEL_PATH)
    METRICS_PATH.write_text(json.dumps(metrics, indent=2) + "\n")


if __name__ == "__main__":
    main()
