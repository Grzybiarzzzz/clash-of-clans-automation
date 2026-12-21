import assert from 'node:assert/strict'
import { test } from 'node:test'

import {
  axisTicks,
  dateRange,
  isolatedPoints,
  labelIndexes,
  linePath,
  valuesByDate
} from '../src/components/stats/chartMath.js'

test('the date range fills in days without records, across months and clock changes', () => {
  assert.deepEqual(dateRange('2026-02-27', '2026-03-02'), ['2026-02-27', '2026-02-28', '2026-03-01', '2026-03-02'])
  assert.equal(dateRange('2025-10-01', '2026-04-30').length, 212)
  assert.deepEqual(dateRange('2026-03-23', '2026-04-06', 7), ['2026-03-23', '2026-03-30', '2026-04-06'])
})

test('missing days are zero for sums and absent for averages', () => {
  const dates = ['2026-01-01', '2026-01-02']
  const rows = [{ date: '2026-01-02', attacks: 5, median_seconds: 20 }]
  assert.deepEqual(valuesByDate(dates, rows, 'attacks', 0), [0, 5])
  assert.deepEqual(valuesByDate(dates, rows, 'median_seconds', null), [null, 20])
})

test('axis ticks are round numbers that cover the maximum', () => {
  assert.deepEqual(axisTicks(287), [0, 100, 200, 300])
  assert.deepEqual(axisTicks(100), [0, 50, 100])
  assert.deepEqual(axisTicks(0.7), [0, 0.2, 0.4, 0.6, 0.8])
  assert.deepEqual(axisTicks(0), [0, 1])
  for (const max of [1, 3, 7, 41, 999, 123456789]) {
    assert.ok(axisTicks(max).at(-1) >= max, `${max}`)
    assert.ok(axisTicks(max).length <= 6, `${max}`)
  }
})

test('a missing value breaks the line, and a lone value is reported as isolated', () => {
  const points = [[0, 1], [10, 2], null, [30, 3], null]
  assert.equal(linePath(points), 'M0.0,1.0L10.0,2.0M30.0,3.0')
  assert.deepEqual(isolatedPoints(points), [[30, 3]])
})

test('x labels include both ends', () => {
  assert.deepEqual(labelIndexes(3, 5), [0, 1, 2])
  assert.deepEqual(labelIndexes(101, 5), [0, 25, 50, 75, 100])
})
