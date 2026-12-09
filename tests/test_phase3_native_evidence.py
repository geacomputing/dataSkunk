from dataskunk.core.models.metadata import Axis, Dataset, Provider, Variable
from dataskunk.explorer.enrichment.consolidate import native_axes


def test_native_axis_attributes_are_not_combined_with_stac_values():
    url='https://example.test/data.zarr/.zmetadata'
    class Cache:
        sources={url:{'sha256':'hash','retrieved_at':'2026-01-01T00:00:00Z'}}
        def json(self,request,fetch=False):
            assert request==url and fetch is False
            return {'metadata':{'elevation/.zattrs':{'axis':'Z','standard_name':'depth','positive':'down','units':'m'},
                                'uo/.zattrs':{'_ARRAY_DIMENSIONS':['time','elevation']}}}
    axis=Axis(name='elevation',axis='z',unit='m',values=[-0.5])
    v=Variable(identifier='uo',dimension_names=['time','elevation'],vertical=[axis])
    dataset=Dataset(identifier='x',provider=Provider(identifier='cmems'),variables=[v],vertical=[axis])
    assert native_axes(dataset,{'assets':{'timeChunked':{'href':'https://example.test/data.zarr'}}},Cache())==2
    assert dataset.vertical[0].values==[-0.5] and dataset.vertical[0].standard_name is None
    assert dataset.extensions['native_coordinate_evidence'][0]['positive']=='down'
    assert dataset.variables[0].extensions['native_coordinate_evidence'][0]['coordinate_values']=='not independently fetched'
    assert native_axes(dataset,{'assets':{'timeChunked':{'href':'https://example.test/data.zarr'}}},Cache())==0
