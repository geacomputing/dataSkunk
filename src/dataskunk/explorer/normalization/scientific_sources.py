"""Preserve source versus product classification evidence."""


def correct_source_classifications(dataset):
    """Supersede legacy product labels that actually describe source inputs."""
    additions = []
    for item in dataset.classifications:
        label = item.get('label')
        if label not in {'in_situ_measurement','numerical_model'} or item.get('status') == 'superseded': continue
        if item.get('certainty') != 'possible' or item.get('source_path') == 'properties.observation_type': continue
        if label == 'numerical_model' and item.get('source_path') not in {'properties.source','properties.sources'}: continue
        item['status'] = 'superseded'
        item['reason'] = 'source input does not establish the distributed product classification'
        replacement = {'label': 'in_situ_source' if label == 'in_situ_measurement' else 'numerical_model_source', 'certainty': 'possible', 'source_path': item.get('source_path', ''), 'evidence': item.get('evidence', '')}
        if replacement not in dataset.classifications and replacement not in additions: additions.append(replacement)
    dataset.classifications.extend(additions)
    return len(additions)
