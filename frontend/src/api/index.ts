import axios from 'axios'

const request = axios.create({
    baseURL: '/api',
    headers: {'X-Requested-With': 'MultiAgent-Search'},
    timeout: 10_000,
})

let refreshing: Promise<unknown> | undefined
request.interceptors.response.use(r => r, async error => {
    const config = error.config
    if (error.response?.status !== 401 || !config || config.retried ||
        ['/auth/login', '/auth/logout', '/auth/refresh'].includes(config.url)) throw error
    config.retried = true
    refreshing ??= request.post('/auth/refresh').finally(() => { refreshing = undefined })
    await refreshing
    return request(config)
})

export default request



