import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client.ts'

// The API owns its limits, so the client asks once instead of hard-coding them.
export function useLimits() {
  return useQuery({ queryKey: ['limits'], queryFn: ({ signal }) => api.limits(signal), staleTime: Infinity })
}
