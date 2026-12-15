export interface Account {
  id: string
  email: string
  display_name: string
  role: 'admin' | 'user'
}
