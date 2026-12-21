#!/usr/bin/env python3
"""Build the "Recent" satellite layer: the newest clear Sentinel-2 imagery of
Dallas, Tarrant, Denton, Collin and Rockwall counties, as web map tiles.

Reads the free, public Sentinel-2 L2A COGs on AWS (no key needed), picks the
newest nearly cloud-free pass for each 100 km grid square, mosaics them,
cuts to the county outline and writes XYZ webp tiles plus meta.json.
Usage: build_recent.py OUT_DIR
"""
import datetime as dt, json, os, re, subprocess, sys, urllib.request

BUCKET = 'https://sentinel-cogs.s3.us-west-2.amazonaws.com'
PREFIX = 'sentinel-s2-l2a-cogs/14/S/{sq}/{y}/{m}/'
SQUARES = ['PB', 'PC', 'QB', 'QC']        # MGRS squares covering the five counties
DAYS = 75                                  # how far back to look
MAX_CLOUD = 3.0                            # percent of the scene
HERE = os.path.dirname(os.path.abspath(__file__))
CUT = os.path.join(HERE, 'counties.geojson')

def get(url):
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()

def scenes(sq, since):
    out, today = [], dt.date.today()
    months = sorted({(d.year, d.month) for d in (since + dt.timedelta(days=i) for i in range((today - since).days + 1))})
    for y, m in months:
        xml = get(f'{BUCKET}/?list-type=2&delimiter=/&prefix=' + PREFIX.format(sq=sq, y=y, m=m)).decode()
        for name in re.findall(r'<Prefix>[^<]*/(S2[ABC]_14S' + sq + r'_(\d{8})_\d_L2A)/</Prefix>', xml):
            out.append((name[1], name[0], f'{BUCKET}/' + PREFIX.format(sq=sq, y=y, m=m) + name[0]))
    return sorted(out, reverse=True)

def main(outdir):
    since = dt.date.today() - dt.timedelta(days=DAYS)
    os.makedirs(outdir, exist_ok=True)
    work = os.path.join(outdir, '_work'); os.makedirs(work, exist_ok=True)
    layers, meta = [], {}
    for sq in SQUARES:
        picked, full = [], False
        for day, name, base in scenes(sq, since):
            if dt.datetime.strptime(day, '%Y%m%d').date() < since:
                continue
            item = json.loads(get(f'{base}/{name}.json'))
            p = item['properties']
            cloud, nodata = p.get('eo:cloud_cover', 100), p.get('s2:nodata_pixel_percentage', 0)
            if cloud > MAX_CLOUD or 'visual' not in item['assets']:
                continue
            picked.append((day, item['assets']['visual']['href'], cloud, nodata))
            if nodata < 5:        # this pass covers the whole square
                full = True
                break
            if len(picked) >= 3:
                break
        if not picked:
            print(f'{sq}: no clear pass in {DAYS} days', file=sys.stderr)
            continue
        print(sq, [(d, round(c, 2), round(n)) for d, _, c, n in picked], 'full' if full else 'partial')
        meta[sq] = [d for d, *_ in picked]
        layers += [href for _, href, *_ in picked]
    if not layers:
        sys.exit('no imagery found')
    # gdalbuildvrt draws later files on top, so list oldest first
    vrt = os.path.join(work, 'mosaic.vrt')
    run(['gdalbuildvrt', '-srcnodata', '0', '-vrtnodata', '0', vrt] + ['/vsicurl/' + h for h in sorted(layers, key=date_of)])
    # warp onto the zoom-14 tile grid, so zoom-14 tiles are plain crops
    W, Z = 20037508.342789244, 14
    res = 2 * W / (256 * 2 ** Z)
    x0, y0, x1, y1 = -97.62, 32.52, -96.27, 33.46     # lon/lat box around the counties
    import math
    tx = lambda lon: int((lon + 180) / 360 * 2 ** Z)
    ty = lambda lat: int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2 ** Z)
    txa, txb, tya, tyb = tx(x0), tx(x1) + 1, ty(y1), ty(y0) + 1
    te = [-W + txa * 256 * res, W - tyb * 256 * res, -W + txb * 256 * res, W - tya * 256 * res]
    raw = os.path.join(work, 'merc.raw')
    run(['gdalwarp', '-overwrite', '-t_srs', 'EPSG:3857', '-tr', repr(res), repr(res), '-te'] + [repr(v) for v in te] +
        ['-cutline', CUT, '-dstalpha', '-r', 'bilinear', '-of', 'ENVI', '-ot', 'Byte',
         '--config', 'GDAL_CACHEMAX', '1024', vrt, raw])
    tile_pyramid(raw, (txb - txa) * 256, (tyb - tya) * 256, txa, tya, Z, 9, os.path.join(outdir, 'tiles'))
    dates = sorted({d for v in meta.values() for d in v})
    fmt = lambda d: dt.datetime.strptime(d, '%Y%m%d').date().isoformat()
    json.dump({'built': dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               'newest': fmt(dates[-1]), 'oldest': fmt(dates[0]),
               'squares': {k: [fmt(d) for d in v] for k, v in meta.items()},
               'source': 'Copernicus Sentinel-2 L2A (ESA), via AWS Open Data'},
              open(os.path.join(outdir, 'meta.json'), 'w'), indent=1)
    subprocess.run(['rm', '-rf', work])

def tile_pyramid(raw, w, h, tx0, ty0, zmax, zmin, out):
    """Cut the band-sequential RGBA raster into XYZ webp tiles, halving it for each lower zoom."""
    import numpy as np
    from PIL import Image
    img = np.fromfile(raw, dtype=np.uint8).reshape(4, h, w).transpose(1, 2, 0)
    n = 0
    for z in range(zmax, zmin - 1, -1):
        rows, cols = img.shape[0] // 256, img.shape[1] // 256
        for r in range(rows):
            for c in range(cols):
                t = img[r * 256:(r + 1) * 256, c * 256:(c + 1) * 256]
                if not t[:, :, 3].any():
                    continue
                d = os.path.join(out, str(z), str(tx0 + c)); os.makedirs(d, exist_ok=True)
                Image.fromarray(np.ascontiguousarray(t)).save(os.path.join(d, f'{ty0 + r}.webp'), 'WEBP', quality=78, method=4)
                n += 1
        if z == zmin:
            break
        # next zoom up: pad to the parent tile grid, then average 2x2 blocks
        px, py = tx0 % 2, ty0 % 2
        H2, W2 = img.shape[0] + py * 256, img.shape[1] + px * 256
        H2 += H2 % 512 and 512 - H2 % 512; W2 += W2 % 512 and 512 - W2 % 512
        big = np.zeros((H2, W2, 4), np.uint8); big[py * 256:py * 256 + img.shape[0], px * 256:px * 256 + img.shape[1]] = img
        f = big.reshape(H2 // 2, 2, W2 // 2, 2, 4).astype(np.uint16)
        a = f[..., 3:4]
        rgb = (f[..., :3] * a).sum((1, 3)) // np.maximum(a.sum((1, 3)), 1)
        img = np.concatenate([rgb, f[..., 3].sum((1, 3))[..., None] // 4], -1).astype(np.uint8)
        tx0, ty0 = tx0 // 2, ty0 // 2
    print(n, 'tiles')

def date_of(href):
    return re.search(r'_(\d{8})_', href).group(1)

def run(cmd):
    print('+', ' '.join(cmd[:3]), '...', flush=True)
    subprocess.run(cmd, check=True)

if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'recent')
