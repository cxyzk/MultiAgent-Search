<template>
  <span class="favicon-slot" :class="kind" :style="{'--site-color': faviconColor(domain)}" aria-hidden="true">
    <img v-if="src && kind !== 'fallback'" :key="domain" class="favicon" :src="src" alt=""
         @load="onLoad" @error="kind = 'fallback'">
    <span v-if="kind === 'pending' || kind === 'fallback'" class="favicon-letter">{{ letter }}</span>
  </span>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {faviconColor, faviconKind, faviconLetter} from '../utils/favicon'
import {hostnameOf} from '../utils/traceView'

const props = defineProps<{url: string}>()
const kind = ref<'pending' | ReturnType<typeof faviconKind>>('pending')

const domain = computed(() => hostnameOf(props.url))
const letter = computed(() => faviconLetter(domain.value))
const src = computed(() => domain.value ? `/api/favicon?domain=${encodeURIComponent(domain.value)}` : '')

watch(domain, () => { kind.value = 'pending' })

function onLoad(event: Event) {
  kind.value = faviconKind(event.target as HTMLImageElement)
}
</script>

<style scoped>
.favicon-slot {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  flex: none;
  border-radius: 50%;
  background: var(--trace-favicon-bg);
  box-shadow: inset 0 0 0 1px var(--trace-favicon-ring);
  overflow: hidden;
  isolation: isolate;
}

.favicon {
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.pending .favicon {
  visibility: hidden;
}

/* 单色图标保留原图形，用站点色呈现深色部分。 */
.favicon-slot.mono {
  background: var(--site-color);
}

.mono .favicon {
  background: white;
  mix-blend-mode: screen;
}

.favicon-letter {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  background: var(--site-color);
  color: white;
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
}
</style>
