import numpy as np
from sklearn.cluster import MiniBatchKMeans
from sklearn.metrics.pairwise import cosine_similarity

RANDOM_SEED = 42

def fit_semantic_prototypes(train_embeddings: np.ndarray, n_prototypes: int = 30) -> MiniBatchKMeans:
    kmeans = MiniBatchKMeans(
        n_clusters=n_prototypes,
        random_state=RANDOM_SEED,
        n_init=10,
        batch_size=10000,   # process in chunks instead of full 2.8M at once
    )
    kmeans.fit(train_embeddings)
    return kmeans

def semantic_anomaly_score(embeddings: np.ndarray, kmeans: MiniBatchKMeans, chunk: int = 200_000) -> np.ndarray:
    # Chunked so millions of rows never need a full float64 copy; same values as one call.
    max_sim = np.concatenate([
        cosine_similarity(embeddings[i:i + chunk], kmeans.cluster_centers_).max(axis=1)
        for i in range(0, len(embeddings), chunk)])
    return 1 - max_sim
