<script setup>
import { computed, ref, watch } from 'vue'
import { useBotState } from '../../composables/useBotState'
import { dateRange, valuesByDate } from './chartMath'
import HistoryChart from './HistoryChart.vue'

const { state } = useBotState()

// A colour belongs to an attack type or a resource, whatever else is on the chart.
// Checked for colour-blind separation on the gray-800 card.
const SBARB = { name: 'Super Barbarian farm', color: '#338ced' }
const BB_GOLD = { name: 'Builder Base gold', color: '#e76624' }
const LOOTED = { name: 'Attacks with loot recorded', color: '#00a888' }
const GOLD = { name: 'Gold', color: '#d28e05' }
const ELIXIR = { name: 'Elixir', color: '#e24d8b' }
const DARK_ELIXIR = { name: 'Dark elixir', color: '#9887ef' }

const RANGES = [
  { label: '7 days', days: 7 },
  { label: '30 days', days: 30 },
  { label: '90 days', days: 90 },
  { label: 'All', days: null }
]

const days = ref(30)
const history = ref(null)
const loading = ref(false)
const failed = ref(false)
let latestRequest = 0

async function load() {
  const request = ++latestRequest
  loading.value = true
  try {
    const response = await fetch(`/api/stats/history${days.value ? `?days=${days.value}` : ''}`)
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const data = await response.json()
    if (request !== latestRequest) return // a newer range was chosen meanwhile
    history.value = data
    failed.value = false
  } catch (e) {
    if (request !== latestRequest) return
    console.error('[Stats] Could not load the history:', e)
    failed.value = true
  }
  loading.value = false
}

// A finished attack adds a record, so the charts follow the loop counter
watch([days, () => state.loop_count], load, { immediate: true })

const dates = computed(() => {
  if (!history.value) return []
  const { unit, ...files } = history.value
  const recorded = Object.values(files).flatMap((rows) => rows.map((row) => row.date)).sort()
  return recorded.length ? dateRange(recorded[0], recorded.at(-1), unit === 'week' ? 7 : 1) : []
})

const charts = computed(() => {
  if (!dates.value.length) return []
  const { unit, loot, sbarb, bb_gold } = history.value

  function series(style, rows, field, empty) {
    return rows.length ? [{ ...style, values: valuesByDate(dates.value, rows, field, empty) }] : []
  }

  return [
    {
      title: `Attacks per ${unit}`,
      series: [
        ...series(SBARB, sbarb, 'attacks', 0),
        ...series(BB_GOLD, bb_gold, 'attacks', 0),
        ...series(LOOTED, loot, 'attacks', 0)
      ]
    },
    {
      title: 'Median attack duration',
      subtitle: 'Seconds, excluding the search for an opponent',
      series: [
        ...series(SBARB, sbarb, 'median_seconds', null),
        ...series(BB_GOLD, bb_gold, 'median_seconds', null)
      ],
      format: (value) => `${value.toFixed(1)} s`
    },
    {
      title: `Gold and elixir looted per ${unit}`,
      series: [...series(GOLD, loot, 'gold', 0), ...series(ELIXIR, loot, 'elixir', 0)]
    },
    { title: `Dark elixir looted per ${unit}`, series: series(DARK_ELIXIR, loot, 'dark_elixir', 0) }
  ].filter((chart) => chart.series.length)
})

// With one series there is no legend, so the subtitle has to say what it is
function subtitle(chart) {
  if (chart.series.length > 1 || chart.title.startsWith(chart.series[0].name)) return chart.subtitle
  return [chart.series[0].name, chart.subtitle].filter(Boolean).join(' · ')
}
</script>

<template>
  <div class="space-y-3 md:space-y-4">
    <div class="flex flex-wrap items-center gap-2" role="group" aria-label="Time range">
      <button
        v-for="range in RANGES"
        :key="range.label"
        type="button"
        class="px-3 py-1.5 rounded-lg text-xs md:text-sm border"
        :class="
          days === range.days
            ? 'bg-gray-600 border-gray-500 text-white'
            : 'bg-gray-800 border-gray-700 text-gray-300 hover:text-white'
        "
        :aria-pressed="days === range.days"
        @click="days = range.days"
      >
        {{ range.label }}
      </button>
    </div>

    <p v-if="failed" class="text-sm text-gray-300 bg-gray-800 rounded-xl border border-gray-700 p-4" role="alert">
      The history could not be loaded. Is the bot application running?
      <button type="button" class="underline underline-offset-2 text-white ml-1" @click="load">Try again</button>
    </p>

    <p
      v-if="history && !charts.length"
      class="text-sm text-gray-300 bg-gray-800 rounded-xl border border-gray-700 p-4"
    >
      No attacks recorded {{ days ? `in the last ${days} days` : 'yet' }}.
    </p>

    <div
      class="grid grid-cols-1 xl:grid-cols-2 gap-3 md:gap-4 transition-opacity"
      :class="{ 'opacity-60': loading && history }"
    >
      <HistoryChart
        v-for="(chart, index) in charts"
        :key="index"
        :title="chart.title"
        :subtitle="subtitle(chart)"
        :dates="dates"
        :unit="history.unit"
        :series="chart.series"
        :format="chart.format"
        class="min-w-0"
      />
    </div>
  </div>
</template>
