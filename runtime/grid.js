// 12 x 8 anchor grid over the safe content area (captions zone excluded).
import { SAFE } from './theme.js';

export const COLS = 12, ROWS = 8;
const CW = SAFE.w / COLS, RH = SAFE.h / ROWS;

export const grid = {
  cols: COLS, rows: ROWS, cellW: CW, cellH: RH, safe: SAFE,
  // box(col,row,colSpan,rowSpan,pad) -> {x,y,w,h,cx,cy,right,bottom}  (fractions allowed)
  box(col, row, colSpan = 1, rowSpan = 1, pad = 8) {
    const x = SAFE.x + col * CW + pad, y = SAFE.y + row * RH + pad;
    const w = colSpan * CW - 2 * pad, h = rowSpan * RH - 2 * pad;
    return { x, y, w, h, cx: x + w / 2, cy: y + h / 2, right: x + w, bottom: y + h };
  },
  // point on the grid lines (col 0..12, row 0..8)
  point(col, row) { return { x: SAFE.x + col * CW, y: SAFE.y + row * RH }; },
  full(pad = 8) { return grid.box(0, 0, COLS, ROWS, pad); },
};
