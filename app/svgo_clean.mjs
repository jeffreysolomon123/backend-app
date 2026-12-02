// stdin SVG -> stdout cleaned SVG. Keeps ids/labels (parts) and the viewBox; inlines <style> rules
// and converts style="" to attributes so colours can be snapped reliably.
import { optimize } from 'svgo';

let src = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', d => (src += d));
process.stdin.on('end', () => {
  try {
    const r = optimize(src, {
      multipass: true,
      plugins: [
        {
          name: 'preset-default',
          params: {
            overrides: {
              cleanupIds: false,          // part ids are what scenes map onto
              removeViewBox: false,
              collapseGroups: false,      // keep labelled groups (parts)
              mergePaths: false,
              convertShapeToPath: false,
              removeUnknownsAndDefaults: { keepDataAttrs: true, keepRoleAttr: true },
              inlineStyles: { onlyMatchedOnce: false },
              removeHiddenElems: true,
            },
          },
        },
        'convertStyleToAttrs',
        'removeDimensions',
        'removeScripts',
        { name: 'removeAttrs', params: { attrs: ['class', 'xml:space'] } },
      ],
    });
    process.stdout.write(r.data);
  } catch (e) {
    process.stderr.write(String(e && e.message || e));
    process.exit(1);
  }
});
