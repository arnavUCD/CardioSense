"""Compact dilated 1D CNN for binary ECG classification."""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from .config import NUM_CLASSES, WINDOW_SAMPLES


class ResidualBlock(nn.Module):
    """Dilated convolution followed by a 1x1 convolution, with a skip connection."""

    def __init__(self, channels: int, dilation: int, dropout: float = 0.1):
        super().__init__()
        self.body = nn.Sequential(
            nn.Conv1d(channels, channels, kernel_size=7, padding=3 * dilation, dilation=dilation, bias=False),
            nn.BatchNorm1d(channels), nn.ReLU(), nn.Dropout(dropout),
            nn.Conv1d(channels, channels, kernel_size=1, bias=False),
            nn.BatchNorm1d(channels),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return F.relu(x + self.body(x))


class ECGCNN(nn.Module):
    """Input: (B, 1, WINDOW_SAMPLES) or (B, WINDOW_SAMPLES). Output: (B, NUM_CLASSES).

    Atrial fibrillation shows up as irregular spacing between beats, so the network has to
    see several beats at once. The stem downsamples by 16 (15.6 frames per second) and the
    dilated blocks then widen the receptive field to about 12 seconds, the whole window.
    """

    def __init__(self, num_classes: int = NUM_CLASSES, in_samples: int = WINDOW_SAMPLES,
                 channels: int = 32, dilations: tuple[int, ...] = (1, 2, 4, 8, 16)):
        super().__init__()
        self.stem = nn.Sequential(
            nn.Conv1d(1, 16, kernel_size=15, stride=2, padding=7, bias=False),
            nn.BatchNorm1d(16), nn.ReLU(), nn.MaxPool1d(2),
            nn.Conv1d(16, channels, kernel_size=11, stride=2, padding=5, bias=False),
            nn.BatchNorm1d(channels), nn.ReLU(), nn.MaxPool1d(2),
        )
        self.blocks = nn.Sequential(*[ResidualBlock(channels, d) for d in dilations])
        self.head = nn.Sequential(nn.Dropout(0.3), nn.Linear(2 * channels, num_classes))
        self.in_samples = in_samples

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        if x.dim() == 2:
            x = x.unsqueeze(1)
        z = self.blocks(self.stem(x))
        return self.head(torch.cat([z.mean(-1), z.amax(-1)], dim=1))


def count_parameters(model: nn.Module) -> int:
    return sum(p.numel() for p in model.parameters() if p.requires_grad)
