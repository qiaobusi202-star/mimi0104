#!/usr/bin/env python3
"""Portable poster workflow helpers. No model API or implicit application control."""
from __future__ import annotations
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_CHECKS = {'copy', 'native_text', 'font_edit', 'reopen', 'visual', 'object_independence', 'cta'}
EXTENSIONS = {'.psd', '.ai', '.png', '.jpg', '.jpeg', '.webp', '.pdf', '.ttf', '.otf', '.json', '.md', '.txt'}
SKIP = {'.git', 'node_modules', '__pycache__', 'python_deps', '.venv', 'venv'}

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write_json(path, value):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def utcnow():
    return dt.datetime.now(dt.timezone.utc).isoformat()

def job_path(root, value):
    """Reject absolute, traversal and symlink escapes on every platform."""
    if not isinstance(value, str) or not value or '\\' in value:
        raise ValueError('Use a nonempty forward-slash relative path')
    p = Path(value)
    if p.is_absolute() or re.match(r'^[A-Za-z]:', value) or '..' in p.parts:
        raise ValueError('Path must stay inside job: ' + value)
    root = Path(root).resolve()
    target = (root / p).resolve()
    if not target.is_relative_to(root):
        raise ValueError('Path escapes job: ' + value)
    return target

def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0

def placement_id(value):
    return isinstance(value, str) and re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', value) is not None

def board_id(row):
    return row.get('placement_id', f"{row['width']}x{row['height']}")

def validate_brief(brief):
    errors = []
    if brief.get('schema_version') != 1:
        errors.append('schema_version must be 1')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', str(brief.get('project_id', ''))):
        errors.append('project_id must be a safe lowercase slug')
    if not isinstance(brief.get('theme'), str) or not brief['theme'].strip():
        errors.append('theme is required')
    copies = brief.get('copy')
    if not isinstance(copies, list) or not copies:
        errors.append('copy must be a nonempty array')
    else:
        ids = []
        for row in copies:
            if not isinstance(row, dict):
                errors.append('copy entries must be objects'); continue
            ids.append(row.get('id'))
            if not row.get('id') or not isinstance(row.get('text'), str) or not row['text'].strip():
                errors.append('each copy entry needs id and actual text')
        if len(set(str(x) for x in ids)) != len(ids):
            errors.append('copy ids must be unique')
    sizes = brief.get('sizes')
    seen = set()
    implicit_sizes = set()
    explicit_sizes = set()
    if not isinstance(sizes, list) or not sizes:
        errors.append('sizes must be a nonempty array')
    else:
        for row in sizes:
            if not isinstance(row, dict):
                errors.append('size entries must be objects'); continue
            w, h = row.get('width'), row.get('height')
            if not positive_int(w) or not positive_int(h):
                errors.append('width and height must be positive integers'); continue
            dimensions = (w, h)
            if 'placement_id' in row:
                if not placement_id(row['placement_id']):
                    errors.append(f'{w}x{h}: invalid placement_id')
                    continue
                explicit_sizes.add(dimensions)
            else:
                implicit_sizes.add(dimensions)
            identifier = board_id(row)
            if identifier in seen:
                errors.append(f'duplicate artboard id {identifier}')
            seen.add(identifier)
            if not isinstance(row.get('cta'), bool):
                errors.append(f'{w}x{h}: cta must be explicit true/false')
    for w, h in sorted(implicit_sizes & explicit_sizes):
        errors.append(f'{w}x{h}: every repeated size needs an explicit placement_id')
    if brief.get('delivery_mode', 'source_and_png') not in ('source_and_png', 'source_only'):
        errors.append('delivery_mode must be source_and_png or source_only')
    if brief.get('target_format') not in {'psd', 'ai', 'figma', 'other'}:
        errors.append('target_format must be explicit psd/ai/figma/other')
    if brief.get('source_fidelity') not in {'original_pixels', 'generation_allowed', 'mixed_declared'}:
        errors.append('source_fidelity must be explicitly declared')
    if not isinstance(brief.get('editable_objects'), list) or not brief['editable_objects']:
        errors.append('editable_objects must declare required independence')
    return errors

def category(w, h):
    if h <= 60 and w / h > 10:
        return 'strip', '精简信息，实际像素检查；CTA按需求，不放复杂商品群。'
    if w / h >= 5:
        return 'ultrawide', '重排横向重心，装饰局部化，主体完整。'
    if w / h >= 2:
        return 'landscape', '文案和主体分区，按横向摄影重新构图。'
    if .85 <= w / h <= 1.18:
        return 'small-square' if max(w, h) <= 400 else 'square', '检查实际显示大小与密度，不默认删除文案。'
    if h / w >= 1.8:
        return 'tall', '重新安排纵向节奏、留白、主体与CTA。'
    return 'portrait', '按实际行宽、层级、商品完整性微调。'

def init_job(path):
    p = Path(path).resolve()
    if p.exists() and any(p.iterdir()):
        raise ValueError('Refusing to initialize a nonempty directory')
    p.mkdir(parents=True, exist_ok=True)
    for name in ('inputs', 'concepts', 'sources', 'exports', 'evidence', 'delivery'):
        (p / name).mkdir()
    slug = re.sub(r'[^a-z0-9-]', '-', p.name.lower()).strip('-')[:64] or 'poster-job'
    brief = {'schema_version': 1, 'project_id': slug, 'theme': '', 'copy': [], 'sizes': [], 'target_format': 'psd', 'source_fidelity': 'original_pixels', 'editable_objects': ['text', 'background', 'products', 'decorations'], 'reference': {'path': None, 'selection_evidence': None}}
    write_json(p / 'brief.json', brief)
    write_json(p / 'state.json', {'schema_version': 1, 'stage': 'intake', 'version': 'v1', 'parent_version': None, 'events': [{'at': utcnow(), 'action': 'initialized'}]})
    write_json(p / 'asset-ledger.json', {'schema_version': 1, 'assets': []})
    write_json(p / 'manifest.json', {'schema_version': 1, 'version': 'v1', 'parent_version': None, 'source_files': [], 'exports': [], 'support_files': []})
    shutil.copyfile(ROOT / 'templates/verification.example.json', p / 'verification.json')
    return {'job': str(p), 'stage': 'intake', 'note': 'Fill actual brief before validate/plan.'}

def plan_job(path):
    p = Path(path).resolve(); brief = read_json(p / 'brief.json')
    errors = validate_brief(brief)
    if errors:
        raise ValueError('; '.join(errors))
    boards = []
    for row in brief['sizes']:
        kind, action = category(row['width'], row['height'])
        boards.append(dict(row, id=board_id(row), layout_type=kind, action=action, status='pending'))
    result = {'created_at': utcnow(), 'brief_sha256': sha256(p / 'brief.json'), 'artboards': boards, 'note': 'Plan only; no artwork generated.'}
    write_json(p / 'plan.json', result)
    return result

def inventory(root, output):
    root = Path(root).resolve(); rows = []
    output_path = Path(output).resolve()
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(x for x in dirs if x not in SKIP and not (Path(current) / x).is_symlink())
        for name in sorted(files):
            p = Path(current) / name
            if p.is_symlink() or p.resolve() == output_path or p.suffix.lower() not in EXTENSIONS:
                continue
            stat = p.stat()
            rows.append({'path': p.relative_to(root).as_posix(), 'bytes': stat.st_size, 'mtime_utc': dt.datetime.fromtimestamp(stat.st_mtime, dt.timezone.utc).isoformat(), 'sha256': sha256(p)})
    result = {'root': str(root), 'recorded_at': utcnow(), 'files': rows, 'note': 'mtime is not approval evidence'}
    write_json(output, result)
    return {'file_count': len(rows), 'output': str(output)}

def png_size(path):
    with Path(path).open('rb') as f:
        b = f.read(24)
    if len(b) != 24 or b[:8] != b'\x89PNG\r\n\x1a\n' or b[12:16] != b'IHDR':
        raise ValueError('Not a PNG with an IHDR header')
    return struct.unpack('>II', b[16:24])

def delivery_errors(root, directory, declared):
    folder = Path(directory).resolve(strict=True)
    if not folder.is_dir() or folder == root or not folder.is_relative_to(root):
        raise ValueError('Delivery must be a dedicated folder inside the job')
    expected = set(declared)
    actual = set()
    errors = []
    for current, dirs, files in os.walk(folder, followlinks=False, onerror=lambda exc: errors.append(str(exc))):
        for name in dirs + files:
            item = Path(current) / name
            if item.is_symlink() or (hasattr(item, 'is_junction') and item.is_junction()):
                errors.append(f'Links are not allowed in delivery: {item.relative_to(root)}')
            elif item.is_file():
                actual.add(item)
    for item in sorted(expected - actual):
        errors.append(f'Declared file outside or missing from delivery: {item.relative_to(root)}')
    for item in sorted(actual - expected):
        errors.append(f'Extra delivery file: {item.relative_to(root)}')
    return errors

def qa_job(path, save=True, delivery=None):
    root = Path(path).resolve(); errors = []; warnings = []; hashes = {}; evidence_hashes = {}
    try:
        brief = read_json(root / 'brief.json'); manifest = read_json(root / 'manifest.json'); verification = read_json(root / 'verification.json')
    except (OSError, ValueError) as exc:
        return {'status': 'failed', 'errors': [str(exc)], 'warnings': [], 'checked_at': utcnow()}
    if not all(isinstance(value, dict) for value in (brief, manifest, verification)):
        return {'status': 'failed', 'errors': ['brief, manifest and verification must be JSON objects'], 'warnings': [], 'checked_at': utcnow()}
    brief_errors = validate_brief(brief)
    errors.extend(brief_errors)
    source_hashes = []
    if manifest.get('schema_version') != 1 or verification.get('schema_version') != 1:
        errors.append('manifest and verification schema_version must be 1')
    for name in ('brief', 'manifest'):
        if verification.get(name + '_sha256') != sha256(root / (name + '.json')):
            errors.append('Verification context is missing or stale: ' + name)
    if not manifest.get('source_files'):
        errors.append('At least one actual native source file is required')
    all_paths = set()
    declared = set()
    export_rows = []
    for key in ('source_files', 'exports', 'support_files'):
        entries = manifest.get(key, [])
        if not isinstance(entries, list):
            errors.append(key + ' must be an array'); continue
        for entry in entries:
            try:
                if not isinstance(entry, dict):
                    raise ValueError(key + ' entries must be objects')
                rel = entry['path']; p = job_path(root, rel)
                if p in all_paths:
                    raise ValueError('Duplicate manifest path: ' + rel)
                all_paths.add(p)
                if key in ('source_files', 'exports'):
                    declared.add(p)
                if not p.is_file() or not p.stat().st_size:
                    raise ValueError('Missing or empty file: ' + rel)
                actual = sha256(p); hashes[rel] = actual
                if actual != entry.get('sha256'):
                    errors.append('Hash mismatch or missing sha256: ' + rel)
                if key == 'source_files':
                    source_hashes.append(actual)
                    target = brief.get('target_format')
                    if target in {'psd', 'ai'} and p.suffix.lower() != '.' + target:
                        errors.append('Wrong native source extension: ' + rel)
                    if target == 'psd':
                        with p.open('rb') as f:
                            if f.read(4) != b'8BPS':
                                errors.append('Source is not a PSD header: ' + rel)
                if key == 'exports':
                    if p.suffix.lower() != '.png':
                        errors.append('Wrong PNG export extension: ' + rel)
                    actual_size = png_size(p)
                    if actual_size != (entry.get('width'), entry.get('height')):
                        errors.append('PNG size differs from manifest: ' + rel)
                    if not all(positive_int(entry.get(axis)) for axis in ('width', 'height')):
                        raise ValueError('PNG manifest dimensions must be positive integers: ' + rel)
                    export_rows.append(entry)
            except (KeyError, TypeError, OSError, ValueError) as exc:
                errors.append(str(exc))
    if not brief_errors:
        if brief.get('delivery_mode') == 'source_only':
            if manifest.get('exports'):
                errors.append('source_only delivery requires an empty exports array')
        else:
            expected = {board_id(row): row for row in brief['sizes']}
            placement_counts = {}
            for row in export_rows:
                size = (row.get('width'), row.get('height'))
                identifier = row.get('placement_id', f'{size[0]}x{size[1]}')
                if not placement_id(identifier):
                    errors.append('Invalid export placement_id: ' + row['path'])
                    continue
                board = expected.get(identifier)
                if board is None or size != (board['width'], board['height']):
                    errors.append('Unexpected export placement or dimensions: ' + row['path'])
                    continue
                if 'placement_id' in board and 'placement_id' not in row:
                    errors.append('Export needs explicit placement_id: ' + row['path'])
                placement_counts[identifier] = placement_counts.get(identifier, 0) + 1
            for identifier in expected:
                if placement_counts.get(identifier) != 1:
                    errors.append(f'{identifier}: expected exactly one PNG export')
    if delivery is not None:
        try:
            errors.extend(delivery_errors(root, delivery, declared))
        except (OSError, ValueError) as exc:
            errors.append(str(exc))
    checks = verification.get('checks', [])
    if not isinstance(checks, list):
        checks = []; errors.append('verification.checks must be an array')
    for source_hash in source_hashes:
        for check_id in sorted(REQUIRED_CHECKS):
            matching = [c for c in checks if isinstance(c, dict) and c.get('id') == check_id and c.get('artifact_sha256') == source_hash]
            if len(matching) != 1:
                errors.append(f'{check_id}: needs one current-source verification entry ({source_hash[:12]})'); continue
            check = matching[0]
            if check.get('status') != 'pass':
                errors.append(check_id + ': not passed')
            if not check.get('method') or not check.get('observer') or not check.get('detail'):
                errors.append(check_id + ': missing method/observer/detail')
            evidence = check.get('evidence')
            if not isinstance(evidence, list) or not evidence:
                errors.append(check_id + ': evidence files required'); continue
            for rel in evidence:
                try:
                    p = job_path(root, rel)
                    if not p.is_file() or not p.stat().st_size:
                        raise ValueError('missing/empty evidence')
                    evidence_hashes[rel] = sha256(p)
                except (OSError, TypeError, ValueError) as exc:
                    errors.append(f'{check_id}: {exc}: {rel}')
    warnings.append('Automated QA checks structure, dimensions and evidence linkage; it cannot prove visual quality or truth of attestations.')
    result = {'status': 'passed' if not errors else 'failed', 'checked_at': utcnow(), 'errors': errors, 'warnings': warnings, 'artifact_hashes': hashes, 'evidence_hashes': evidence_hashes, 'brief_sha256': sha256(root / 'brief.json'), 'manifest_sha256': sha256(root / 'manifest.json'), 'verification_sha256': sha256(root / 'verification.json')}
    if save:
        write_json(root / 'qa-report.json', result)
    return result

def package_job(job, output, allow_unverified=False):
    root = Path(job).resolve(); report = qa_job(root)
    if report['status'] != 'passed' and not allow_unverified:
        raise ValueError('QA failed; see qa-report.json. Working drafts require --allow-unverified.')
    out = Path(output).resolve()
    if out.suffix.lower() != '.zip':
        raise ValueError('Package output must have .zip extension')
    if report['status'] != 'passed' and 'WORKING-DRAFT' not in out.stem:
        out = out.with_name(out.stem + '-WORKING-DRAFT.zip')
    if out.exists():
        raise ValueError('Refusing to overwrite an existing package: ' + str(out))
    manifest = read_json(root / 'manifest.json')
    paths = {'brief.json', 'manifest.json', 'verification.json', 'qa-report.json'}
    for key in ('source_files', 'exports', 'support_files'):
        for row in manifest.get(key, []):
            paths.add(row['path'])
    paths.update(report.get('evidence_hashes', {}))
    resolved = []
    for rel in sorted(paths):
        p = job_path(root, rel)
        if p == out:
            raise ValueError('Package cannot include itself')
        if not p.is_file():
            if allow_unverified:
                continue
            raise ValueError('Missing package file: ' + rel)
        resolved.append((rel, p))
    out.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation; recheck file bytes immediately before packing.
    with tempfile.TemporaryFile() as temp:
        with zipfile.ZipFile(temp, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for rel, p in resolved:
                expected = report.get('artifact_hashes', {}).get(rel) or report.get('evidence_hashes', {}).get(rel)
                if rel in ('brief.json', 'manifest.json', 'verification.json'):
                    expected = report.get(rel[:-5] + '_sha256')
                data = p.read_bytes()
                if expected and hashlib.sha256(data).hexdigest() != expected:
                    raise ValueError('File changed during packaging: ' + rel)
                z.writestr(rel, data)
            z.writestr('PACKAGE-STATUS.txt', ('VERIFIED EVIDENCE RECORDED' if report['status'] == 'passed' else 'WORKING-DRAFT — NOT VERIFIED') + '\nAutomated QA does not prove visual quality.\n')
        temp.seek(0)
        with out.open('xb') as destination:
            shutil.copyfileobj(temp, destination)
    return {'output': str(out), 'status': report['status'], 'sha256': sha256(out)}

def inspect_psd(path, output, preview=None):
    from psd_tools import PSDImage
    from psd_tools.constants import Tag
    p = Path(path).resolve(); psd = PSDImage.open(p); rows = []
    for layer in psd.descendants():
        row = {'name': layer.name, 'kind': layer.kind, 'bbox': list(layer.bbox), 'visible': layer.is_visible()}
        if layer.kind == 'type':
            row['text'] = layer.text
            try:
                row['font_resources'] = [str(f.get('Name')) for f in layer.resource_dict['FontSet']]
            except (KeyError, AttributeError, TypeError):
                row['font_resources'] = []
        rows.append(row)
    top = []
    for l in psd:
        item = {'name': l.name, 'kind': l.kind, 'bbox': list(l.bbox)}
        for tag_name in ('ARTBOARD_DATA1', 'ARTBOARD_DATA2', 'ARTBOARD_DATA3'):
            tag = getattr(Tag, tag_name, None)
            if tag is None: continue
            data = l.tagged_blocks.get_data(tag)
            if data:
                try:
                    rect = data[b'artboardRect']
                    item['artboard_rect'] = [float(rect[k].value) for k in (b'Left', b'Top ', b'Rght', b'Btom')]
                except (KeyError, AttributeError, TypeError) as exc:
                    item['artboard_read_error'] = str(exc)
                break
        top.append(item)
    result = {'source': str(p), 'sha256': sha256(p), 'size': list(psd.size), 'top_level': top, 'layers': rows, 'note': 'FontSet may include unused fonts; not an installed-font or editability test.'}
    if preview:
        image = psd.topil()
        if image is None: raise ValueError('PSD has no saved composite; render in target editor')
        preview_path = Path(preview).resolve()
        if preview_path == p or preview_path.exists(): raise ValueError('Refusing to overwrite preview or source')
        preview_path.parent.mkdir(parents=True, exist_ok=True); image.save(preview_path)
        result['saved_composite'] = str(preview_path)
    write_json(output, result)
    return {'output': str(output), 'layers': len(rows), 'sha256': result['sha256']}

def audit_font(path, text):
    from fontTools.ttLib import TTFont
    font = TTFont(path); cmap = font.getBestCmap() or {}; names = font['name']
    get = lambda n: sorted({v.toUnicode() for v in names.names if v.nameID == n})
    values = get(1) + get(2) + get(6)
    risk = any(re.search(r'poster\s*match|trace|subset|match\s*v\d', n, re.I) for n in values)
    result = {'path': str(Path(path).resolve()), 'sha256': sha256(path), 'family': get(1), 'style': get(2), 'postscript': get(6), 'unicode_count': len(cmap), 'missing': sorted({c for c in text if not c.isspace() and ord(c) not in cmap}), 'subset_risk_name': risk, 'note': 'Coverage and metadata do not establish a complete authentic font; verify official provenance and test target editor.'}
    font.close(); return result

def validate_layout(config, base):
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    def color(v):
        return isinstance(v, str) and re.fullmatch(r'[0-9A-Fa-f]{6}', v)
    if config.get('schema_version') != 1:
        raise ValueError('layout schema_version must be 1')
    if not config.get('name') or not config.get('output_dir'):
        raise ValueError('layout needs name and output_dir')
    master = config.get('master_name', 'master.psd')
    if Path(master).name != master or '/' in master or '\\' in master or not master.lower().endswith('.psd'):
        raise ValueError('master_name must be a safe PSD filename')
    boards = config.get('artboards'); ids = set(); boxes = []
    if not isinstance(boards, list) or not boards:
        raise ValueError('layout needs artboards')
    for b in boards:
        identifier = b.get('id', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', identifier) or identifier in ids:
            raise ValueError('artboard ids must be unique safe slugs')
        ids.add(identifier)
        if not positive_int(b.get('width')) or not positive_int(b.get('height')):
            raise ValueError('invalid artboard dimensions')
        if not color(b.get('background')):
            raise ValueError('background must be 6-digit hex')
        origin = b.get('origin')
        if not isinstance(origin, list) or len(origin) != 2 or any(not num(v) or v < 0 for v in origin):
            raise ValueError('origin needs two nonnegative finite numbers')
        box = (origin[0], origin[1], origin[0] + b['width'], origin[1] + b['height'])
        for a in boxes:
            if min(box[2], a[2]) > max(box[0], a[0]) and min(box[3], a[3]) > max(box[1], a[1]):
                raise ValueError('artboards must not overlap')
        boxes.append(box); layer_ids = set()
        if not isinstance(b.get('layers'), list):
            raise ValueError('layers must be an array')
        for l in b['layers']:
            if not l.get('id') or l['id'] in layer_ids:
                raise ValueError('layer ids must be unique in each board')
            layer_ids.add(l['id']); kind = l.get('type')
            if kind not in {'text', 'rect', 'polygon', 'image', 'clone'}:
                raise ValueError('unsupported layer type: ' + str(kind))
            if kind != 'polygon' and any(not num(l.get(k)) for k in ('x', 'y')):
                raise ValueError('layer x/y must be finite')
            if kind in {'text', 'rect', 'polygon'} and not color(l.get('color')):
                raise ValueError('invalid color')
            if kind == 'text':
                if not isinstance(l.get('text'), str) or not l['text'] or not isinstance(l.get('font'), str) or not l['font'] or not num(l.get('size')) or l['size'] <= 0:
                    raise ValueError('text requires actual text, font and positive size')
                if 'tracking' in l and not num(l['tracking']):
                    raise ValueError('tracking must be finite')
            if kind in {'rect', 'image'} and any(not num(l.get(k)) or l[k] <= 0 for k in ('width', 'height')):
                raise ValueError('image/rect dimensions must be positive')
            if kind == 'polygon':
                points = l.get('points')
                if not isinstance(points, list) or len(points) < 3 or any(not isinstance(p, list) or len(p) != 2 or not all(num(v) for v in p) for p in points):
                    raise ValueError('polygon needs at least three finite points')
            if kind in {'image', 'clone'}:
                key = 'path' if kind == 'image' else 'source'
                source = Path(l.get(key, ''))
                source = (base / source).resolve() if not source.is_absolute() else source.resolve()
                if not source.is_file():
                    raise ValueError('Missing input asset: ' + str(source))
                l[key] = source.as_posix()
                if kind == 'clone' and (not isinstance(l.get('layer_path'), list) or not l['layer_path'] or not all(isinstance(n, str) and n for n in l['layer_path'])):
                    raise ValueError('clone needs a nonempty layer_path array')
    out = Path(config['output_dir'])
    config['output_dir'] = ((base / out).resolve() if not out.is_absolute() else out.resolve()).as_posix()
    config['master_name'] = master
    test = config.get('edit_test')
    if test is not None:
        if not isinstance(test, dict) or any(not isinstance(test.get(k), str) or not test[k] for k in ('latin_font', 'cjk_font', 'latin_text', 'cjk_text')):
            raise ValueError('edit_test needs actual latin/cjk font names and test text')
        if boards[0]['width'] < 400 or boards[0]['height'] < 400:
            raise ValueError('Place a representative >=400x400 artboard first for the optional edit_test, or run a separate native font proof')
    return config

def emit_photoshop(layout, output):
    layout = Path(layout).resolve(); config = validate_layout(read_json(layout), layout.parent)
    target = Path(output).resolve()
    if target.exists():
        raise ValueError('Refusing to overwrite JSX')
    if Path(config['output_dir']).exists():
        raise ValueError('Use a new output directory, not an existing version')
    engine = (ROOT / 'scripts/photoshop_engine.jsx').read_text(encoding='utf-8')
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(config, ensure_ascii=True, allow_nan=False)
    target.write_text('#target photoshop\nvar POSTER_AGENT_LAYOUT = ' + payload + ';\n' + engine, encoding='utf-8')
    return {'jsx': str(target), 'status': 'generated_not_executed', 'output_dir': config['output_dir']}

def contact_sheet(paths, output):
    from PIL import Image, ImageDraw
    if not paths:
        raise ValueError('Provide actual image exports')
    columns = min(4, len(paths)); width = columns * 400; rows = math.ceil(len(paths) / columns)
    sheet = Image.new('RGB', (width, rows * 560), '#eeeeee'); d = ImageDraw.Draw(sheet)
    for i, p in enumerate(paths):
        with Image.open(p) as im:
            im = im.convert('RGBA'); im.thumbnail((380, 510))
            x = (i % columns) * 400; y = (i // columns) * 560
            d.text((x + 10, y + 8), f'{i+1}: {Path(p).stem.encode("ascii", "replace").decode()}', fill='#111111')
            sheet.paste(im, (x + (400-im.width)//2, y + 36), im)
    out = Path(output)
    if out.exists():
        raise ValueError('Refusing to overwrite contact sheet')
    out.parent.mkdir(parents=True, exist_ok=True); sheet.save(out)
    return {'output': str(out), 'image_count': len(paths)}

def skill_files(root):
    return {p.relative_to(root).as_posix(): sha256(p) for p in Path(root).rglob('*') if p.is_file() and not p.is_symlink() and not any(x in SKIP for x in p.relative_to(root).parts)}

def install(host, dest=None):
    defaults = {'codex': Path.home()/'.codex/skills', 'claude': Path.home()/'.claude/skills', 'gemini': Path.home()/'.gemini/skills'}
    if host == 'generic' and dest is None:
        raise ValueError('generic host needs --dest skill-root-directory')
    base = Path(dest).expanduser().resolve() if dest else defaults[host]
    target = base / ROOT.name
    if target.resolve() == ROOT:
        return {'status': 'already_at_target', 'path': str(target)}
    if target.exists():
        if skill_files(target) == skill_files(ROOT):
            return {'status': 'identical_existing_install', 'path': str(target)}
        raise ValueError('Different skill already exists; preserve it and choose a new --dest')
    base.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    return {'status': 'installed_files', 'path': str(target), 'note': 'Verify discovery in target host; copying does not prove loading.'}

def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('doctor')
    for cmd in ('init', 'validate', 'plan', 'qa'):
        sp = sub.add_parser(cmd); sp.add_argument('job')
        if cmd == 'qa':
            sp.add_argument('--delivery', help='Check the actual delivery folder against declared PSD/PNG files')
    sp = sub.add_parser('inventory'); sp.add_argument('root'); sp.add_argument('--out', required=True)
    sp = sub.add_parser('inspect-psd'); sp.add_argument('file'); sp.add_argument('--out', required=True); sp.add_argument('--preview')
    sp = sub.add_parser('audit-font'); sp.add_argument('file'); sp.add_argument('--text', default='ABCxyz 2026 $50 70% 新增中文测试')
    sp = sub.add_parser('emit-photoshop'); sp.add_argument('layout'); sp.add_argument('--out', required=True)
    sp = sub.add_parser('contact-sheet'); sp.add_argument('images', nargs='+'); sp.add_argument('--out', required=True)
    sp = sub.add_parser('package'); sp.add_argument('job'); sp.add_argument('--out', required=True); sp.add_argument('--allow-unverified', action='store_true')
    sp = sub.add_parser('install'); sp.add_argument('--host', choices=['codex', 'claude', 'gemini', 'generic'], required=True); sp.add_argument('--dest')
    a = p.parse_args(argv)
    try:
        if a.command == 'doctor':
            result = {'python': sys.version, 'platform': platform.platform(), 'skill_root': str(ROOT), 'optional_modules': {m: importlib.util.find_spec(m) is not None for m in ('PIL', 'psd_tools', 'fontTools')}, 'native_editor': 'not_probed', 'note': 'No model API or application connection is implied.'}
        elif a.command == 'init': result = init_job(a.job)
        elif a.command == 'validate':
            errors = validate_brief(read_json(Path(a.job)/'brief.json')); result = {'status': 'failed' if errors else 'passed', 'errors': errors}
        elif a.command == 'plan': result = plan_job(a.job)
        elif a.command == 'qa': result = qa_job(a.job, delivery=a.delivery)
        elif a.command == 'inventory': result = inventory(a.root, a.out)
        elif a.command == 'inspect-psd': result = inspect_psd(a.file, a.out, a.preview)
        elif a.command == 'audit-font': result = audit_font(a.file, a.text)
        elif a.command == 'emit-photoshop': result = emit_photoshop(a.layout, a.out)
        elif a.command == 'contact-sheet': result = contact_sheet(a.images, a.out)
        elif a.command == 'package': result = package_job(a.job, a.out, a.allow_unverified)
        elif a.command == 'install': result = install(a.host, a.dest)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get('status') == 'failed' else 0
    except (ValueError, OSError, KeyError, TypeError, ImportError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    raise SystemExit(main())
