// The arithmetic behind HistoryChart.vue, kept free of Vue and the DOM so that it can be tested with node.

const DAY_MS = 24 * 60 * 60 * 1000

/** Every date from the first to the last one, `step` days apart, as YYYY-MM-DD. */
export function dateRange(first, last, step = 1) {
  const dates = []
  for (let t = Date.parse(first); t <= Date.parse(last); t += step * DAY_MS) {
    dates.push(new Date(t).toISOString().slice(0, 10))
  }
  return dates
}

/**
 * One value per date. A date without records gets `empty`: 0 for amounts that add up,
 * null for averages, which do not exist without records.
 */
export function valuesByDate(dates, rows, field, empty) {
  const byDate = new Map(rows.map((row) => [row.date, row[field]]))
  return dates.map((date) => byDate.get(date) ?? empty)
}

/** Round axis values from 0 to at least `max`: steps of 1, 2 or 5 times a power of ten. */
export function axisTicks(max, count = 4) {
  if (!(max > 0)) return [0, 1]
  const rough = max / count
  const power = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 5, 10].find((multiple) => multiple * power >= rough * (1 - 1e-9)) * power
  const ticks = []
  for (let i = 0; i <= Math.ceil(max / step - 1e-9); i++) {
    ticks.push(Number((i * step).toPrecision(12)))
  }
  return ticks
}

/** SVG path through [x, y] points, where a null point breaks the line. */
export function linePath(points) {
  let path = ''
  let drawing = false
  for (const point of points) {
    if (point) path += `${drawing ? 'L' : 'M'}${point[0].toFixed(1)},${point[1].toFixed(1)}`
    drawing = Boolean(point)
  }
  return path
}

/** Points with no neighbour: a line cannot show them, so they need a dot. */
export function isolatedPoints(points) {
  return points.filter((point, i) => point && !points[i - 1] && !points[i + 1])
}

/** Indexes of at most `count` evenly spaced x labels, always including the first and the last. */
export function labelIndexes(length, count) {
  if (length <= count) return Array.from({ length }, (_, i) => i)
  return Array.from({ length: count }, (_, i) => Math.round((i * (length - 1)) / (count - 1)))
}
