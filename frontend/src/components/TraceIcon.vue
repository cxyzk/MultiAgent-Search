<template>
  <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none"
       stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
    <path :d="paths.get(name === 'tavily_search' ? 'search' : name) ?? fallback" :stroke="colors.get(name) ?? 'currentColor'"/>
  </svg>
</template>

<script lang="ts">
const colors = new Map([
  ['plan', 'var(--trace-violet)'],
  ['load_skill', 'var(--trace-violet)'],
  ['session_summary', 'var(--trace-violet)'],
  ['manage_memory', 'var(--trace-violet)'],
  ['tavily_search', 'var(--trace-blue)'],
  ['search_agent', 'var(--trace-blue)'],
  ['search', 'var(--trace-blue)'],
  ['supplement', 'var(--trace-blue)'],
  ['recall_research', 'var(--trace-blue)'],
  ['assess', 'var(--trace-green)'],
  ['recall_evidence', 'var(--trace-green)'],
  ['fetch_url', 'var(--trace-teal)'],
  ['kb_search', 'var(--trace-teal)'],
  ['weather_agent', 'var(--trace-teal)'],
  ['get_weather', 'var(--trace-teal)'],
])

const fallback = 'M14 7a5 5 0 0 0-6 6l-5 5a2 2 0 0 0 3 3l5-5a5 5 0 0 0 6-6l-3 3-3-3z'
const paths = new Map([
  ['clock', 'M12 3a9 9 0 1 1-9 9M12 7v5l3 2M4 8h.1M7 4.5h.1'],
  ['close', 'M5 5l14 14M19 5 5 19'],
  ['arrow', 'M9 5l7 7-7 7'],
  ['search_agent', 'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M2.5 12h19M12 2.5q-8 9.5 0 19 8-9.5 0-19'],
  ['plan', 'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1'],
  ['search', 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6'],
  ['supplement', 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6M7 10h6M10 7v6'],
  ['assess', 'M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8.5 11.5l2.5 2.5 5-5'],
  ['fetch_url', 'M5 3h10l4 4v14H5zM14 3v5h5M9 12h6M9 16h5'],
  ['kb_search', 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14'],
  ['session_summary', 'M5 4h14q2 0 2 2v10q0 2-2 2H9l-6 4V6q0-2 2-2M7 9h10M7 13h6'],
  ['manage_memory', 'M5 4q0-1 1-1h12q1 0 1 1v17l-7-5-7 5z'],
  ['recall_research', 'M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v5l3 2'],
  ['recall_evidence', 'M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2'],
  ['load_skill', 'M12 2l10 5-10 5L2 7zM2 12l10 5 10-5M2 17l10 5 10-5'],
  ['weather_agent', 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1 1M18 18l1 1M5 19l1-1M18 6l1-1'],
  ['get_weather', 'M7 20a5 5 0 0 1-1-10 7 7 0 0 1 14 1 4.5 4.5 0 0 1-2 9z'],
])
</script>

<script setup lang="ts">
defineProps<{name: string}>()
</script>
