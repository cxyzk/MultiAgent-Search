export interface Account {
  id: number
  email: string
  display_name: string
  role: 'admin' | 'user'
}
