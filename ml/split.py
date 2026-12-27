"""Leakage checks and deterministic grouped splits for labeled transaction rows."""
import random


def assert_disjoint_groups(train_rows, test_rows, fields=("dataset_id", "bank_id", "format_id")):
    for field in fields:
        train = {row.get(field) for row in train_rows if row.get(field) not in (None, "", "unknown")}
        test = {row.get(field) for row in test_rows if row.get(field) not in (None, "", "unknown")}
        overlap = train & test
        if overlap:
            raise ValueError(f"leakage: {field} appears in both splits ({len(overlap)} values)")
    train_text = {text for row in train_rows
                  if (text := row.get("description_redacted", row.get("narration", "")))}
    test_text = {text for row in test_rows
                 if (text := row.get("description_redacted", row.get("narration", "")))}
    if train_text & test_text:
        raise ValueError(f"leakage: {len(train_text & test_text)} exact text duplicates cross splits")


def grouped_split(rows, group_field="format_id", test_fraction=0.2, seed=41):
    """Keep each group together; fail closed if identifiers are missing."""
    if not 0 < test_fraction < 1:
        raise ValueError("test_fraction must be between 0 and 1")
    groups = {}
    for row in rows:
        group = row.get(group_field)
        if group in (None, "", "unknown"):
            raise ValueError(f"missing group value: {group_field}")
        groups.setdefault(group, []).append(row)
    if len(groups) < 2:
        raise ValueError("at least two distinct groups are required")
    names = list(groups)
    random.Random(seed).shuffle(names)
    target = max(1, round(len(rows) * test_fraction))
    test_names, count = [], 0
    for name in names:
        if count >= target and test_names:
            break
        test_names.append(name)
        count += len(groups[name])
    test_set = set(test_names)
    test = [row for name, group in groups.items() if name in test_set for row in group]
    train = [row for name, group in groups.items() if name not in test_set for row in group]
    assert_disjoint_groups(train, test, fields=(group_field,))
    return train, test
