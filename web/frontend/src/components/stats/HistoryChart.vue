<script setup>
import { computed, onMounted, onUnmounted, ref, useId } from 'vue'
import { axisTicks, isolatedPoints, labelIndexes, linePath } from './chartMath'

const props = defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  dates: { type: Array, required: true },
  unit: { type: String, default: 'day' }, // or 'week', where a date is the Monday
  // [{ name, color, values }] with one value (or null) per date
  series: { type: Array, required: true },
  format: { type: Function, default: (value) => new Intl.NumberFormat().format(value) }
})

const HEIGHT = 200
const MARGIN = { top: 10, right: 12, bottom: 24, left: 44 }

const titleId = useId()
const plot = ref(null)
const width = ref(600)
const active = ref(null) // index of the date under the pointer or the keyboard cursor
const showTable = ref(false)

let observer = null
onMounted(() => {
  observer = new ResizeObserver(([entry]) => {
    if (entry.contentRect.width > 0) width.value = entry.contentRect.width
  })
  observer.observe(plot.value)
})
onUnmounted(() => observer?.disconnect())

const right = computed(() => width.value - MARGIN.right)
const bottom = HEIGHT - MARGIN.bottom

const ticks = computed(() => axisTicks(Math.max(0, ...props.series.flatMap((s) => s.values.map((v) => v ?? 0)))))

function x(index) {
  if (props.dates.length === 1) return (MARGIN.left + right.value) / 2
  return MARGIN.left + (index / (props.dates.length - 1)) * (right.value - MARGIN.left)
}

function y(value) {
  return bottom - (value / ticks.value.at(-1)) * (bottom - MARGIN.top)
}

const lines = computed(() =>
  props.series.map((s) => {
    const points = s.values.map((value, i) => (value === null ? null : [x(i), y(value)]))
    return { ...s, path: linePath(points), dots: isolatedPoints(points) }
  })
)

const xLabels = computed(() => labelIndexes(props.dates.length, width.value < 420 ? 3 : 5))

const compact = new Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 })
const plain = new Intl.NumberFormat()
function tickLabel(value) {
  return ticks.value.at(-1) >= 10000 ? compact.format(value) : plain.format(value)
}

const dayFormat = new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', timeZone: 'UTC' })
const fullDayFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' })
function day(index) {
  return dayFormat.format(new Date(props.dates[index]))
}
function period(index) {
  const date = fullDayFormat.format(new Date(props.dates[index]))
  return props.unit === 'week' ? `Week of ${date}` : date
}
function shown(value) {
  return value === null ? 'no records' : props.format(value)
}

function onPointer(event) {
  const position = event.clientX - plot.value.getBoundingClientRect().left
  const share = (position - MARGIN.left) / (right.value - MARGIN.left)
  active.value = Math.min(props.dates.length - 1, Math.max(0, Math.round(share * (props.dates.length - 1))))
}

function onKey(event) {
  const last = props.dates.length - 1
  const current = active.value ?? last
  const target = { ArrowLeft: current - 1, ArrowRight: current + 1, Home: 0, End: last }[event.key]
  if (target === undefined) return
  event.preventDefault()
  active.value = Math.min(last, Math.max(0, target))
}

// The range may shrink while a date is selected
const activeIndex = computed(() => (active.value !== null && active.value < props.dates.length ? active.value : null))

const tooltipStyle = computed(() => {
  const position = x(activeIndex.value)
  return position > width.value / 2
    ? { right: `${width.value - position + 10}px` }
    : { left: `${position + 10}px` }
})
</script>

<template>
  <section class="bg-gray-800 rounded-xl border border-gray-700 p-3 md:p-4" :aria-labelledby="titleId">
    <div class="flex items-start justify-between gap-3 mb-2">
      <div>
        <h3 :id="titleId" class="text-sm md:text-base font-semibold text-white">{{ title }}</h3>
        <p v-if="subtitle" class="text-xs text-gray-400">{{ subtitle }}</p>
      </div>
      <button
        type="button"
        class="text-xs text-gray-300 hover:text-white underline underline-offset-2 shrink-0"
        :aria-pressed="showTable"
        @click="showTable = !showTable"
      >
        {{ showTable ? 'Show chart' : 'Show table' }}
      </button>
    </div>

    <ul v-if="series.length > 1" class="flex flex-wrap gap-x-4 gap-y-1 mb-2 text-xs text-gray-300">
      <li v-for="s in series" :key="s.name" class="flex items-center gap-1.5">
        <span class="w-4 h-0.5 rounded" :style="{ backgroundColor: s.color }"></span>{{ s.name }}
      </li>
    </ul>

    <div
      v-show="!showTable"
      ref="plot"
      class="relative touch-pan-y rounded focus-visible:outline-2 focus-visible:outline-blue-400"
      tabindex="0"
      role="group"
      :aria-label="`${title}. Use the arrow keys to read the values ${unit} by ${unit}.`"
      @pointermove="onPointer"
      @pointerdown="onPointer"
      @pointerleave="active = null"
      @keydown="onKey"
      @blur="active = null"
    >
      <svg :width="width" :height="HEIGHT" class="block w-full" aria-hidden="true">
        <g v-for="tick in ticks" :key="tick">
          <line :x1="MARGIN.left" :x2="right" :y1="y(tick)" :y2="y(tick)" stroke="#374151" stroke-width="1" />
          <text
            :x="MARGIN.left - 8"
            :y="y(tick)"
            dy="0.32em"
            text-anchor="end"
            class="fill-gray-400 text-[11px] tabular-nums"
          >{{ tickLabel(tick) }}</text>
        </g>
        <text
          v-for="(index, i) in xLabels"
          :key="index"
          :x="x(index)"
          :y="HEIGHT - 6"
          :text-anchor="dates.length === 1 ? 'middle' : i === 0 ? 'start' : i === xLabels.length - 1 ? 'end' : 'middle'"
          class="fill-gray-400 text-[11px]"
        >{{ day(index) }}</text>

        <line
          v-if="activeIndex !== null"
          :x1="x(activeIndex)"
          :x2="x(activeIndex)"
          :y1="MARGIN.top"
          :y2="bottom"
          stroke="#9ca3af"
          stroke-width="1"
        />
        <g v-for="line in lines" :key="line.name">
          <path :d="line.path" fill="none" :stroke="line.color" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />
          <circle v-for="dot in line.dots" :key="dot[0]" :cx="dot[0]" :cy="dot[1]" r="4" :fill="line.color" stroke="#1f2937" stroke-width="2" />
          <circle
            v-if="activeIndex !== null && line.values[activeIndex] !== null"
            :cx="x(activeIndex)"
            :cy="y(line.values[activeIndex])"
            r="5"
            :fill="line.color"
            stroke="#1f2937"
            stroke-width="2"
          />
        </g>
      </svg>

      <div
        v-if="activeIndex !== null"
        class="absolute top-2 pointer-events-none bg-gray-900 border border-gray-600 rounded-lg px-3 py-2 text-xs whitespace-nowrap shadow-lg"
        :style="tooltipStyle"
        role="status"
      >
        <div class="text-gray-400 mb-1">{{ period(activeIndex) }}</div>
        <div v-for="s in series" :key="s.name" class="flex items-center gap-2">
          <span class="w-3 h-0.5 rounded" :style="{ backgroundColor: s.color }"></span>
          <span class="font-semibold text-white tabular-nums">{{ shown(s.values[activeIndex]) }}</span>
          <span class="text-gray-400">{{ s.name }}</span>
        </div>
      </div>
    </div>

    <div v-if="showTable" class="overflow-auto max-h-56">
      <table class="w-full text-xs text-gray-300">
        <thead class="sticky top-0 bg-gray-800 text-gray-400">
          <tr>
            <th scope="col" class="text-left font-medium py-1 pr-3">{{ unit === 'week' ? 'Week' : 'Day' }}</th>
            <th v-for="s in series" :key="s.name" scope="col" class="text-right font-medium py-1 pl-3">{{ s.name }}</th>
          </tr>
        </thead>
        <tbody class="tabular-nums">
          <tr v-for="(date, index) in dates" :key="date" class="border-t border-gray-700">
            <th scope="row" class="text-left font-normal py-1 pr-3 whitespace-nowrap">{{ period(index) }}</th>
            <td v-for="s in series" :key="s.name" class="text-right py-1 pl-3">{{ shown(s.values[index]) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>
