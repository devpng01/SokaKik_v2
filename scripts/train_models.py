# scripts/train_models.py
import argparse
import joblib
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit
import lightgbm as lgb
from app import create_app, db
from app.models import Match, Prediction, EventLog
from scripts.feature_engineering import build_features

MODEL_STORE = "models/"

def load_matches():
    # load matches from DB into DataFrame
    from sqlalchemy import text
    q = text("SELECT * FROM matches WHERE season < :current_season")
    # add your filtering logic
    # convert to pandas...
    return pd.DataFrame([])

def train_1x2():
    df = load_matches()
    X = ...  # features
    y = ...  # 0/1/2 for home/draw/away
    tscv = TimeSeriesSplit(n_splits=5)
    models = []
    for train_idx, val_idx in tscv.split(X):
        trX, vaX = X.iloc[train_idx], X.iloc[val_idx]
        trY, vaY = y.iloc[train_idx], y.iloc[val_idx]
        lgb_train = lgb.Dataset(trX, label=trY)
        lgb_eval = lgb.Dataset(vaX, label=vaY, reference=lgb_train)
        params = {"objective":"multiclass","num_class":3,"metric":"multi_logloss"}
        gbm = lgb.train(params, lgb_train, valid_sets=[lgb_eval], early_stopping_rounds=50, verbose_eval=20)
        models.append(gbm)
    joblib.dump(models, MODEL_STORE + "lgb_1x2.pkl")
    print("Saved 1X2 models")

if __name__ == "__main__":
    train_1x2()
