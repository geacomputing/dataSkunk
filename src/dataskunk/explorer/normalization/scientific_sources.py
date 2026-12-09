"""Preserve source versus product classification evidence."""


def correct_source_classifications(dataset):
    """Supersede legacy product labels that actually describe source inputs."""
    additions = []
    for item in dataset.classifications:
        if item.get('label') != 'in_situ_measurement' or item.get('status') == 'superseded': continue
        if item.get('certainty') != 'possible' or item.get('source_path') == 'properties.observation_type': continue
        item['status'] = 'superseded'
        item['reason'] = 'source input does not establish distributed product observation geometry'
        replacement = {'label': 'in_situ_source', 'certainty': 'possible', 'source_path': item.get('source_path', ''), 'evidence': item.get('evidence', '')}
        if replacement not in dataset.classifications and replacement not in additions: additions.append(replacement)
    dataset.classifications.extend(additions)
    return len(additions)
