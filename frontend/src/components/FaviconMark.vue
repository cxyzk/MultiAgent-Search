<template>
  <span ref="slotEl" class="favicon-slot" aria-hidden="true">
    <img v-if="src && !failed" class="favicon" :src="src" alt=""
         @load="onLoad" @error="failed = true">
    <span v-if="failed || !ready" class="favicon-letter">{{ letter }}</span>
  </span>
</template>

<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {faviconLetter, faviconLooksWeak} from '../utils/favicon'
import {hostnameOf} from '../utils/traceView'

const props = defineProps<{url: string}>()
const slotEl = ref<HTMLElement>()
const failed = ref(false)
const ready = ref(false)

const domain = computed(() => hostnameOf(props.url))
const letter = computed(() => faviconLetter(domain.value))
const src = computed(() => domain.value ? `/api/favicon?domain=${encodeURIComponent(domain.value)}` : '')

watch(() => props.url, () => {
  failed.value = !src.value
  ready.value = false
}, {immediate: true})

function onLoad(event: Event) {
  const image = event.target as HTMLImageElement
  const backdrop = slotEl.value ? getComputedStyle(slotEl.value).backgroundColor : ''
  if (faviconLooksWeak(image, backdrop)) {
    failed.value = true
    ready.value = false
    return
  }
  ready.value = true
}
</script>

<style scoped>
.favicon-slot {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  flex: none;
  border-radius: 50%;
  background: var(--trace-favicon-bg);
  box-shadow: inset 0 0 0 1px var(--trace-favicon-ring);
  overflow: hidden;
}

.favicon {
  width: 12px;
  height: 12px;
  object-fit: contain;
}

.favicon-letter {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  color: var(--trace-chip-fg);
  font-size: 9px;
  font-weight: 600;
  line-height: 1;
}
</style>
