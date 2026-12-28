export const settingsMobileQuery = '(max-width: 768px), (max-height: 500px) and (pointer: coarse)'

export const settingsSections = ['general', 'appearance', 'shortcuts', 'personalization', 'account', 'knowledge'] as const
export type SettingsSection = typeof settingsSections[number]
