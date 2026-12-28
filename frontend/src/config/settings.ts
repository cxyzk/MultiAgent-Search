import {ref, watch} from 'vue'

export const settingsMobileQuery = '(max-width: 768px), (max-height: 500px) and (pointer: coarse)'

export const settingsSections = ['general', 'appearance', 'shortcuts', 'personalization', 'account', 'knowledge', 'users'] as const
export type SettingsSection = typeof settingsSections[number]

export const ctrlEnter = ref(localStorage.getItem('send_ctrl_enter') === '1')
watch(ctrlEnter, v => localStorage.setItem('send_ctrl_enter', v ? '1' : '0'))
