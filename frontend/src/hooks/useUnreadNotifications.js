import { useQuery } from '@tanstack/react-query';
import { notificationApi } from '../api';
import { useAuth } from '../context/AuthContext';

// Unread notification count for the shell chrome (the sidebar badge). Shares the
// ['notifications'] cache with the Notifications page, so it adds no extra
// request once that page has loaded.
export function useUnreadNotifications() {
  const { user } = useAuth();
  const { data = [] } = useQuery({
    queryKey: ['notifications'],
    queryFn: async () => (await notificationApi.list()) || [],
    // The platform account has no inbox — the API refuses it — so the shell must
    // not ask for a count it can never show.
    enabled: Boolean(user) && user.role !== 'super_admin',
  });
  return data.filter((n) => !n.is_read).length;
}
