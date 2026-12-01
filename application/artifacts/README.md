# artifacts/

Research outputs the app loads (copied from `research/data/processed/`, git-ignored):
`bgl_parsed`, `bgl_cleaned`, `bgl_calibrated_view_scores`, `bgl_fusion_scores`,
`bgl_fusion_weights`, `bgl_threshold_outputs`, `bgl_structural_features` (all `.parquet`) and
`split_indices.json`. Load them from `backend/`:

    ..\.venv\Scripts\python.exe -m app.cli import-artifacts
