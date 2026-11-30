# Model card | SignalBench v1

- **Intended use:** reproducible learning and local CPU fit timing; not a production monitoring or automated decision system.
- **Target:** simulated binary service incident. Inputs are latency, retry rate, CPU fraction, queue depth, and missing heartbeat rate. None are collected from James's computer or real users.
- **Model:** scikit-learn histogram gradient boosting, 90 iterations, 15 maximum leaves, learning rate 0.08. Early stopping disabled to preserve the external chronological split. Comparison baseline ranks events only by latency.
- **Split:** ordered 60/20/20 train/validation/test. Synthetic feature and target drift begins at the test boundary. No row overlap; event index excluded from features. Both cutoffs use validation labels only.
- **Measurements:** average precision and cutoff-specific precision, recall, F1 and confusion counts; separate fit, inference and total timings. Pin versions for repeatability, but exact timings and floating point behavior can vary by system.
- **Limits:** only a single scripted drift scenario and showcase seed; independently generated events do not model real incident bursts or cross-service outages. The target generator favors the available nonlatency features. Greater model AP does not imply a better policy under a recall requirement.
- **Test environment:** Linux cloud, x86-64, Python 3.12.14, NumPy 2.3.5, scikit-learn 1.8.0. Linux reported CPU topology unavailable and used logical-core detection. The run specifies a separate thread limit. No Windows, GPU, or real telemetry run verified. No serialized model is emitted or loaded.
