import {createApp} from "vue";
import './style.css'
import 'highlight.js/styles/github.css'
import './config/theme'
import App from './App.vue'

import router from './router'

const app = createApp(App).use(router)
void router.isReady().then(() => app.mount('#app'))
