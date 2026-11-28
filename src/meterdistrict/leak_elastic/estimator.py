from sklearn.linear_model import ElasticNet


def fit_water_loss_estimate_estimator(features, night_flow_receipt_outcomes):
    if features.ndim != 2 or len(features) != len(night_flow_receipt_outcomes):
        raise ValueError('misaligned_training_rows')
    water_loss_estimate_estimator = ElasticNet(alpha=.06, l1_ratio=.35, max_iter=4000)
    water_loss_estimate_estimator.fit(features, night_flow_receipt_outcomes)
    return water_loss_estimate_estimator
