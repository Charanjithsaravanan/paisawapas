from ml.dataset_adapters import normalize_sikhonow, normalize_tarizvi


def test_tarizvi_preserves_kind_mapping_and_does_not_claim_status():
    row = {"text": "UPI/P2P/123456 debit", "label": {"direction": "debit", "amount": 20,
            "reference": "123456"}, "meta": {"kind": "upi_p2p_dr", "id": "x"}}
    result = normalize_tarizvi(row, "train")
    assert result["payment_type"] == "upi_p2p"
    assert result["transaction_status"] == "UNKNOWN"
    assert result["label_provenance"]["source_label"] == row["label"]
    assert result["label_provenance"]["source_meta"] == row["meta"]


def test_tarizvi_refund_kind_is_not_promoted_to_reversal():
    row = {"text": "UPI refund credited", "label": {"direction": "credit", "amount": 20},
           "meta": {"kind": "upi_refund", "id": "y"}}
    result = normalize_tarizvi(row, "test_ood")
    assert result["payment_type"] is None
    assert result["transaction_status"] == "UNKNOWN"
    assert result["transaction_direction"] == "credit"


def test_sikhonow_keeps_status_separate_from_bank_outcome():
    result = normalize_sikhonow({"txn_id": "t1", "status": "FAILED", "txn_type": "P2M",
                                 "failure_reason": "LIMIT_EXCEEDED"})
    assert result["transaction_status"] == "FAILED"
    assert result["payment_type"] == "upi_merchant"
    assert result["debit"] is None and result["credit"] is None
    assert result["label_provenance"]["status_is_verified_bank_outcome"] is False
    assert "Synthetic dataset by SikhoNow" in result["label_provenance"]["license_attribution"]
