"""Conservative overlap of conditional calendar request selections."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def selection_overlaps(selection, interval):
    """True/False/None: request selection overlaps, does not overlap, or unknown."""
    try:
        start,end=(datetime.fromisoformat(str(v).replace('Z','+00:00')) for v in interval)
        start=start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start.astimezone(timezone.utc)
        end=end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end.astimezone(timezone.utc)
        if start>end:return None
        def integers(key,minimum,maximum):
            value=selection.get(key)
            if not isinstance(value,list) or not value:return None
            if not all(isinstance(v,str) and v.isdigit() and minimum<=int(v)<=maximum for v in value):return None
            return sorted({int(v) for v in value})
        years=integers('year',1,9999);months=integers('month',1,12);days=integers('day',1,31)
        if years is None:return None
        eligible=[y for y in years if start.year<=y<=end.year]
        if not eligible:return False
        if months is None or days is None:return None
        times=selection.get('time')
        if not isinstance(times,list) or not times:return None
        minutes=[]
        for value in times:
            if not isinstance(value,str):return None
            parts=value.split(':')
            if len(parts)!=2 or not all(p.isdigit() for p in parts):return None
            hour,minute=map(int,parts)
            if not (0<=hour<24 and 0<=minute<60):return None
            minutes.append(hour*60+minute)
        for year in eligible:
            for month in months:
                for day in days:
                    try: date=datetime(year,month,day,tzinfo=timezone.utc)
                    except ValueError:continue
                    if date>end or date+timedelta(days=1)<=start:continue
                    if any(start <= date+timedelta(minutes=minute) <= end for minute in minutes):return True
        return False
    except (ValueError,TypeError,OverflowError):return None


def conditional_time_possible(claims, interval):
    outcomes=[]
    for claim in claims:
        if not claim.semantic_validation.get('conditional_nominal'):continue
        rows=claim.semantic_validation.get('constraint_rows')
        if not rows:return None  # product documentation without request rows
        for row in rows:
            selection=row.get('selection') if isinstance(row,dict) else None
            outcomes.append(selection_overlaps(selection,interval) if isinstance(selection,dict) else None)
    if any(outcome is True for outcome in outcomes):return True
    if not outcomes or any(outcome is None for outcome in outcomes):return None
    return False


def conditional_axis_time_possible(axes, vertical, interval):
    from dataskunk.explorer.normalization.science import convert_coordinate, vertical_kind
    kind,low,high,unit=vertical;outcomes=[]
    for axis in axes:
        if not axis.extensions.get('request_option_only') or vertical_kind(axis)['kind']!=kind:continue
        try:
            if not any(low<=convert_coordinate(value,axis.unit,unit)<=high for value in (axis.values or [])):continue
        except (ValueError,TypeError,RuntimeError):return None
        rows=axis.extensions.get('constraint_rows')
        if not rows:return None
        for row in rows:
            selection=row.get('selection') if isinstance(row,dict) else None
            outcomes.append(selection_overlaps(selection,interval) if isinstance(selection,dict) else None)
    if any(outcome is True for outcome in outcomes):return True
    if not outcomes or any(outcome is None for outcome in outcomes):return None
    return False


def same_constraint_rows_possible(claims, axes, requested_resolution, vertical, interval=None):
    """Check that conditional cadence and level can come from the same row."""
    import json
    from dataskunk.explorer.normalization.science import convert_coordinate, resolution, vertical_kind
    low,high,unit=requested_resolution
    lo=resolution(high if low==0 else low,unit); hi=resolution(high,unit)
    if lo.get('status')!='normalized' or hi.get('status')!='normalized' or lo.get('unit')!=hi.get('unit'):return None
    if low==0:lo['value']=0
    def row_key(row):
        if not isinstance(row,dict) or not isinstance(row.get('row_index'),int) or not isinstance(row.get('provenance'),dict) or not row['provenance'].get('source'):return None
        if interval is not None and selection_overlaps(row.get('selection') or {},interval) is not True:return None
        return (json.dumps(row['provenance'],sort_keys=True),row['row_index'])
    time_rows=set(); level_rows=set(); has_time=has_level=False
    for claim in claims:
        if not claim.semantic_validation.get('conditional_nominal'):continue
        value=resolution(claim.value)
        if value.get('status')!='normalized' or value.get('unit')!=lo['unit'] or not lo['value']<=value['value']<=hi['value']:continue
        rows=claim.semantic_validation.get('constraint_rows')
        if not rows:return None
        has_time=True;time_rows.update(key for row in rows if (key:=row_key(row)) is not None)
    kind,zlow,zhigh,zunit=vertical
    for axis in axes:
        if not axis.extensions.get('request_option_only') or vertical_kind(axis)['kind']!=kind:continue
        try:
            if not any(zlow<=convert_coordinate(value,axis.unit,zunit)<=zhigh for value in (axis.values or [])):continue
        except (ValueError,TypeError,RuntimeError):return None
        rows=axis.extensions.get('constraint_rows')
        if not rows:return None
        has_level=True;level_rows.update(key for row in rows if (key:=row_key(row)) is not None)
    if not has_time or not has_level:return None
    return bool(time_rows & level_rows)
