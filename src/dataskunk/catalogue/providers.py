"""Metadata-only STAC clients for the three official catalogues."""
import asyncio
from urllib.parse import urljoin, urlsplit
import httpx

ENDPOINTS = {
    'cds': 'https://cds.climate.copernicus.eu/api/catalogue/v1/collections',
    'ads': 'https://ads.atmosphere.copernicus.eu/api/catalogue/v1/collections',
    'cmems': 'https://stac.marine.copernicus.eu/metadata/catalog.stac.json',
}


def links(doc, rel, base):
    return [urljoin(base, item['href']) for item in doc.get('links', [])
            if isinstance(item, dict) and item.get('rel') == rel and isinstance(item.get('href'), str)]


async def harvest(provider, concurrency=8):
    root = ENDPOINTS[provider]
    host = urlsplit(root).hostname
    semaphore = asyncio.Semaphore(concurrency)
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, headers={'User-Agent':'DataSkunk/1.0 metadata-only'}) as client:
        async def fetch(url):
            if urlsplit(url).scheme != 'https' or urlsplit(url).hostname != host:
                raise ValueError('catalogue link points outside provider host')
            async with semaphore:
                for attempt in range(3):
                    try:
                        response = await client.get(url)
                        response.raise_for_status()
                        doc = response.json()
                        if not isinstance(doc, dict): raise ValueError('catalogue response is not an object')
                        return doc
                    except (httpx.HTTPError, ValueError):
                        if attempt == 2: raise
                        await asyncio.sleep(0.5 * 2**attempt)
        if provider != 'cmems':
            url, seen, docs = root, set(), []
            while url:
                if url in seen: raise ValueError('pagination cycle')
                seen.add(url)
                page = await fetch(url)
                collections = page.get('collections')
                if not isinstance(collections, list): raise ValueError('invalid collections response')
                for doc in collections:
                    if not isinstance(doc, dict) or not doc.get('id'): raise ValueError('invalid collection')
                    self_links = links(doc, 'self', url)
                    source = self_links[0] if self_links else root.rstrip('/') + '/' + doc['id']
                    docs.append((source, doc))
                following = links(page, 'next', url)
                url = following[0] if following else None
            return docs
        node = await fetch(root)
        if node.get('type') not in ('Catalog','Collection'): raise ValueError('invalid STAC root')
        pending, seen, targets, collections = links(node,'child',root), {root}, [], []
        while pending:
            batch = [u for u in dict.fromkeys(pending) if u not in seen]
            seen.update(batch)
            pending = []
            for url, doc in zip(batch, await asyncio.gather(*(fetch(u) for u in batch))):
                pending.extend(links(doc,'child',url))
                if doc.get('type') == 'Collection':
                    collections.append((url, doc))
                    targets.extend(links(doc,'item',url))
        targets = list(dict.fromkeys(targets))
        return collections + list(zip(targets, await asyncio.gather(*(fetch(u) for u in targets))))
