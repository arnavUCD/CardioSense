# CardioSense: ECG arrhythmia detection

[![tests](https://github.com/arnavUCD/CardioSense/actions/workflows/tests.yml/badge.svg)](https://github.com/arnavUCD/CardioSense/actions/workflows/tests.yml)

A 48,000-parameter neural network that reads 10 seconds of single-lead ECG and says whether the rhythm is normal, arrhythmic, or too unclear to call. It runs on a laptop with no cloud service.

![A normal window and an atrial fibrillation window from a held-out patient record](docs/examples.png)

This is the machine learning part of CardioSense, a wearable ECG monitor our team of three built in 24 hours at HackDavis 2026. I built the model. The [team repository](https://github.com/vcro45/CardioSense) has the full system, including the iPhone app, the signal simulator and the dashboards.

## Results

Scored once on 2,741 windows from 17 patient records the model never saw:

| | Hackathon model | Current model |
|---|---:|---:|
| Accuracy | 90.9% | **93.8%** |
| Macro F1 | 0.907 | **0.937** |
| Arrhythmia recall | 88.7% | **89.2%** |
| Normal recall | 92.6% | **97.5%** |
| Parameters | 43,362 | 47,698 |
| How the training epoch was chosen | best **test** score | fixed in advance |

The last row matters most. See below.

## What I fixed after the hackathon

**The first score was optimistic.** The hackathon code kept whichever epoch scored best on the test records. When I chose the epoch on separate validation records instead, the same network's test accuracy fell to 78%. In cross-validation its macro F1 moved between 0.69 and 0.82 from one epoch to the next, so 90.9% was a lucky stopping point.

**The network couldn't see the rhythm.** Atrial fibrillation shows up as uneven spacing between beats, but the first network's receptive field was shorter than one heartbeat. I replaced its later layers with dilated convolutions that cover the whole 10-second window, and added augmentation for things that differ between patients but don't matter: gain, swapped leads, muscle noise, breathing drift.

I compared recipes with 5-fold cross-validation on the training records only, grouped by patient record:

| Recipe | Macro F1 | ROC AUC |
|---|---:|---:|
| Hackathon network | 0.69 to 0.82, depending on the epoch | 0.80 |
| + augmentation and learning-rate schedule | 0.85 | 0.93 |
| + dilated convolutions (current) | **0.87** | **0.92** |

The current row is the run recorded in [`metrics.json`](artifacts/metrics.json); an earlier run of the same recipe gave 0.90 and 0.96. Individual folds ranged from 0.77 to 0.95, so results depend heavily on which patients are held out. **Treat 0.87 as the better guide to new patients**, and the 0.937 test score as a favorable draw.

## When it declines to answer

`predict_ecg` returns `Uncertain` when confidence is under 60%, the signal is flat, or too few heartbeats can be found. On 100 fifteen-second clips from the held-out records, the model's own verdict was right 96 times. With `Uncertain` counted as wrong, it scored 91.

## Use it

The trained weights are in the repository, so no download or training is needed.

```bash
git clone https://github.com/arnavUCD/CardioSense.git
cd CardioSense
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python predict_cli.py recording.csv --sample-rate 250
```

```python
from cardiosense.predict import predict_ecg
from cardiosense.stream import ECGStream

predict_ecg(samples, sample_rate=360)       # resampled to 250 Hz for you

stream = ECGStream(sample_rate=250)         # or push live chunks
result = stream.push(chunk)                 # None until 10 seconds have arrived
```

Each result includes the label, class probabilities, heart rate, heart-rate variability and any signal-quality warnings.

## Test it

```bash
pip install pytest
python -m pytest
```

The tests cover signal processing, inference and streaming, and run on every push.

## Train it

Put the CSV exports of the [MIT-BIH Atrial Fibrillation](https://physionet.org/content/afdb/) and [MIT-BIH Arrhythmia](https://physionet.org/content/mitdb/) databases in the folders named in [`config.py`](cardiosense/config.py), then:

```bash
python -m cardiosense.train --cv          # cross-validate on the training records
python -m cardiosense.train               # train, then score the test records
python -m scripts.validate_100            # the 100-clip check above
```

```
cardiosense/
  data.py           rhythm annotations -> labelled 10 s windows, split by record
  signal_utils.py   filtering, R-peak detection, heart-rate variability
  model.py          the network
  train.py          training, cross-validation, metrics
  predict.py        one-shot inference and the Uncertain rules
  stream.py         rolling-buffer inference
artifacts/          trained weights and metrics.json
```

## Limits

- **Not a medical device.** It has had no clinical validation and must not be used for diagnosis.
- **Small patient sample.** 17 test records is few patients, and cross-validation suggests performance on new ones would be lower than the test score. The same test records were also used during the hackathon.
- **Clinical recordings only.** It has never been tested on signals from our own patch.
- **It misses about 1 in 9 arrhythmia windows.**
- **"Arrhythmia" is one broad class.** It covers atrial fibrillation, flutter, bigeminy, heart block and more. The model doesn't say which.

## Credits

Built with Varun Choudhary and [pratham137](https://github.com/pratham137) at HackDavis 2026. Data: MIT-BIH databases, PhysioNet. The code in this repository is under the [MIT license](LICENSE).
