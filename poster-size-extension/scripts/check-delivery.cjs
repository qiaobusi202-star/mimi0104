'use strict';

const fs = require('node:fs');
const path = require('node:path');

function readHeader(file) {
  const handle = fs.openSync(file, 'r');
  try {
    const bytes = Buffer.alloc(33);
    return bytes.subarray(0, fs.readSync(handle, bytes, 0, bytes.length, 0));
  } finally {
    fs.closeSync(handle);
  }
}

function actualSize(file, type) {
  const bytes = readHeader(file);
  if (type === 'png') {
    const signature = Buffer.from('89504e470d0a1a0a', 'hex');
    if (bytes.length < 33 || !bytes.subarray(0, 8).equals(signature) ||
        bytes.readUInt32BE(8) !== 13 || bytes.toString('ascii', 12, 16) !== 'IHDR') {
      throw new Error('invalid PNG header');
    }
    return [bytes.readUInt32BE(16), bytes.readUInt32BE(20)];
  }

  if (bytes.length < 26 || bytes.toString('ascii', 0, 4) !== '8BPS' ||
      bytes.readUInt16BE(4) !== 1) {
    throw new Error('invalid Photoshop PSD header');
  }
  return [bytes.readUInt32BE(18), bytes.readUInt32BE(14)];
}

function positiveInteger(value) {
  return Number.isSafeInteger(value) && value > 0;
}

function verify(directory, manifest) {
  if (!Array.isArray(manifest.psd) || !manifest.psd.length || !Array.isArray(manifest.png)) {
    throw new Error('manifest requires a non-empty psd array and a png array');
  }

  const listed = new Set();
  const problems = [];
  const present = new Map(fs.readdirSync(directory, { withFileTypes: true })
    .map(entry => [entry.name, entry]));

  for (const type of ['psd', 'png']) {
    for (const entry of manifest[type]) {
      const { file, width, height } = entry;
      if (typeof file !== 'string' || /[\\/:]/.test(file) ||
          path.extname(file).toLowerCase() !== '.' + type) {
        throw new Error('each manifest entry must be a local .' + type + ' filename');
      }
      if (listed.has(file.toLowerCase())) {
        throw new Error('duplicate manifest filename: ' + file);
      }
      listed.add(file.toLowerCase());

      const hasSize = type === 'png' || width !== undefined || height !== undefined;
      if (hasSize && (!positiveInteger(width) || !positiveInteger(height))) {
        throw new Error('invalid expected dimensions: ' + file);
      }
      if (!present.get(file)?.isFile()) {
        problems.push('missing regular file: ' + file);
        continue;
      }

      try {
        const [actualWidth, actualHeight] = actualSize(path.join(directory, file), type);
        if (!actualWidth || !actualHeight) {
          throw new Error('invalid header dimensions');
        }
        if (hasSize && (width !== actualWidth || height !== actualHeight)) {
          problems.push(file + ' expected ' + width + 'x' + height +
            ', got ' + actualWidth + 'x' + actualHeight);
        }
      } catch (error) {
        problems.push(file + ': ' + error.message);
      }
      present.delete(file);
    }
  }

  for (const name of present.keys()) {
    problems.push('unexpected directory entry: ' + name);
  }
  return problems;
}

try {
  const [directory, manifestFile] = process.argv.slice(2);
  if (!directory || !manifestFile || process.argv.length !== 4) {
    throw new Error('usage: node check-delivery.cjs <delivery-dir> <manifest.json>');
  }
  const manifest = JSON.parse(fs.readFileSync(manifestFile, 'utf8').replace(/^\uFEFF/, ''));
  const problems = verify(directory, manifest);
  if (problems.length) {
    console.error(problems.join('\n'));
    process.exitCode = 1;
  } else {
    console.log('PASS: ' + manifest.psd.length + ' PSD and ' + manifest.png.length +
      ' PNG file headers and expected entries checked. Verify artboards and editability in Photoshop.');
  }
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
