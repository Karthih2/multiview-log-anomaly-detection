import numpy as np
import pandas as pd

def cluster_incidents(df: pd.DataFrame, is_anomaly: np.ndarray, time_window: str = "10min") -> pd.Series:
    """
    Groups flagged anomalies into incident clusters based on time proximity.
    Two anomalies belong to the same incident if they occur within
    `time_window` of each other (chained — if A is within window of B, and
    B is within window of C, all three join one incident even if A and C
    are further apart than the window alone).
    """
    anomaly_df = df[is_anomaly].copy().sort_values("time")
    
    time_diffs = anomaly_df["time"].diff()
    window_td = pd.Timedelta(time_window)
    
    new_incident = (time_diffs > window_td) | (time_diffs.isna())
    incident_id = new_incident.cumsum()
    
    anomaly_df["incident_id"] = incident_id
    return anomaly_df["incident_id"]
