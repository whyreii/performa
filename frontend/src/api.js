import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  withCredentials: true,
  headers: {
    'Accept': 'application/json',
  },
});

// Session storage. "Remember me" keeps the session in localStorage (survives a
// browser restart); otherwise it lives in sessionStorage and ends with the browser.
export const getStoredToken = () => {
  try {
    return localStorage.getItem('performa_token') || sessionStorage.getItem('performa_token');
  } catch {
    return null;
  }
};

// The store that holds the signed-in user: the same one as the token.
export const userStore = () => {
  try {
    return localStorage.getItem('performa_token') ? localStorage : sessionStorage;
  } catch {
    return sessionStorage;
  }
};

export const storeSession = (token, remember) => {
  try {
    const target = remember ? localStorage : sessionStorage;
    const other = remember ? sessionStorage : localStorage;
    target.setItem('performa_token', token);
    other.removeItem('performa_token');
  } catch {}
};

export const clearStoredSession = () => {
  for (const store of [localStorage, sessionStorage]) {
    try {
      store.removeItem('performa_user');
      store.removeItem('performa_token');
    } catch {}
  }
};

// Request interceptor: attach Bearer token if present (dual-mode auth for dev)
apiClient.interceptors.request.use((config) => {
  try {
    const token = getStoredToken();
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  } catch {}

  if (import.meta.env.DEV) {
    config.metadata = { start: performance.now() };
    console.debug(`[api] -> ${config.method?.toUpperCase()} ${config.url}`);
  }

  return config;
});

// Response interceptor: dev logging + handle 401 Unauthorized
apiClient.interceptors.response.use(
  (response) => {
    if (import.meta.env.DEV) {
      const start = response.config?.metadata?.start;
      const ms = start ? (performance.now() - start).toFixed(1) : '?';
      console.debug(
        `[api] <- ${response.status} ${response.config?.method?.toUpperCase()} ${response.config?.url} (${ms}ms)`
      );
    }
    return response;
  },
  (error) => {
    if (import.meta.env.DEV) {
      const config = error.config || {};
      const start = config.metadata?.start;
      const ms = start ? (performance.now() - start).toFixed(1) : '?';
      console.warn(
        `[api] !! ${error.response?.status ?? 'ERR'} ${config.method?.toUpperCase()} ${config.url} (${ms}ms)`,
        error.message
      );
    }

    if (error.response && error.response.status === 401) {
      clearStoredSession();
      window.dispatchEvent(new CustomEvent('performa:unauthorized'));
    }
    return Promise.reject(error);
  }
);

// Normalize FastAPI errors (including 422 detail list)
export function getApiErrorMessage(error, defaultMsg = 'An unexpected error occurred.') {
  if (!error) return defaultMsg;
  if (error.response?.data?.detail) {
    const detail = error.response.data.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail.map((d) => d.msg || JSON.stringify(d)).join(', ');
    }
    return JSON.stringify(detail);
  }
  // axios flags a request that never got a response with code ERR_NETWORK and
  // the message "Network Error", which tells the user nothing — say something
  // actionable instead. Other no-response errors keep their own message.
  if (!error.response && error.code === 'ERR_NETWORK') {
    return "Can't reach the server. Check your connection and try again.";
  }
  return error.message || defaultMsg;
}

// Authentication API methods
export const authApi = {
  login: async (email, password, rememberMe = false) => {
    const params = new URLSearchParams();
    params.append('username', email.trim());
    params.append('password', password);
    params.append('remember_me', rememberMe ? 'true' : 'false');

    const response = await apiClient.post('/api/auth/login', params, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    });
    return response.data; // { access_token, token_type }
  },
  register: async ({ fullName, email, organizationName, password, consent }) => {
    const response = await apiClient.post('/api/auth/register', {
      full_name: fullName.trim(),
      email: email.trim(),
      organization_name: organizationName.trim(),
      password,
      consent: Boolean(consent),
    });
    return response.data; // { access_token, token_type }
  },
  forgotPassword: async (email) => {
    const response = await apiClient.post('/api/auth/forgot-password', { email: email.trim() });
    return response.data;
  },
  verifyEmail: async (token) => {
    const response = await apiClient.post('/api/auth/verify-email', { token });
    return response.data; // { access_token, token_type }
  },
  resendVerification: async (email) => {
    const response = await apiClient.post('/api/auth/resend-verification', { email: email.trim() });
    return response.data;
  },
  resetPassword: async (token, newPassword) => {
    const response = await apiClient.post('/api/auth/reset-password', {
      token,
      new_password: newPassword,
    });
    return response.data; // { access_token, token_type }
  },
  getCurrentUser: async () => {
    const response = await apiClient.get('/api/auth/me');
    return response.data; // UserResponse: { id, email, full_name, role, organization_id, is_active }
  },
  logout: async () => {
    const response = await apiClient.post('/api/auth/logout');
    return response.data;
  },
  changePassword: async (currentPassword, newPassword) => {
    const response = await apiClient.post('/api/auth/change-password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return response.data;
  },
  updateProfile: async (payload) => {
    const response = await apiClient.patch('/api/auth/me', payload);
    return response.data;
  },
};

// Organization (tenant) API methods
export const organizationApi = {
  update: async (name) => {
    const response = await apiClient.patch('/api/organization', { name });
    return response.data;
  },
};

// KPI Rubric configuration API methods
export const kpiApi = {
  list: async () => {
    const response = await apiClient.get('/api/kpi-rubrics');
    return response.data;
  },
  update: async (competency, data) => {
    const response = await apiClient.put(`/api/kpi-rubrics/${competency}`, data);
    return response.data;
  },
  saveAll: async (items) => {
    const response = await apiClient.put('/api/kpi-rubrics', { items });
    return response.data;
  },
  history: async () => {
    const response = await apiClient.get('/api/kpi-rubrics/history');
    return response.data;
  },
  templates: async () => {
    const response = await apiClient.get('/api/kpi-rubrics/templates');
    return response.data;
  },
  reset: async () => {
    const response = await apiClient.post('/api/kpi-rubrics/reset');
    return response.data;
  },
};

// Employer-defined custom KPI API methods (non-statutory; never affects the
// 4.0 standard, the ML model, or the competency audit chain).
export const customKpiApi = {
  list: async (params = {}) => {
    const response = await apiClient.get('/api/custom-kpis', { params });
    return response.data;
  },
  create: async (data) => {
    const response = await apiClient.post('/api/custom-kpis', data);
    return response.data;
  },
  update: async (id, data) => {
    const response = await apiClient.put(`/api/custom-kpis/${id}`, data);
    return response.data;
  },
  remove: async (id) => {
    const response = await apiClient.delete(`/api/custom-kpis/${id}`);
    return response.data;
  },
  suggestCourse: async (name) => {
    const response = await apiClient.post('/api/custom-kpis/suggest-course', { name });
    return response.data;
  },
};

// Which employer-defined KPIs a given employee is rated on (at most five).
export const employeeCustomKpiApi = {
  get: async (employeeId) => {
    const response = await apiClient.get(`/api/custom-kpis/employees/${employeeId}`);
    return response.data;
  },
  set: async (employeeId, customKpiIds) => {
    const response = await apiClient.put(`/api/custom-kpis/employees/${employeeId}`, {
      custom_kpi_ids: customKpiIds,
    });
    return response.data;
  },
};

// Employer-defined rubric templates — named presets of the five competencies,
// applied per employee (ARCHITECTURE.md §2).
export const kpiTemplateApi = {
  list: async () => {
    const response = await apiClient.get('/api/kpi-templates');
    return response.data;
  },
  create: async (data) => {
    const response = await apiClient.post('/api/kpi-templates', data);
    return response.data;
  },
  update: async (id, data) => {
    const response = await apiClient.put(`/api/kpi-templates/${id}`, data);
    return response.data;
  },
  remove: async (id) => {
    const response = await apiClient.delete(`/api/kpi-templates/${id}`);
    return response.data;
  },
  assign: async (employeeId, templateId) => {
    const response = await apiClient.put(`/api/employees/${employeeId}/kpi-template`, {
      template_id: templateId,
    });
    return response.data;
  },
};

// Employee API methods
export const employeeApi = {
  list: async (params = {}) => {
    const response = await apiClient.get('/api/employees/', { params });
    return response.data;
  },
  scanMilestones: async () => {
    const response = await apiClient.post('/api/employees/milestones/scan');
    return response.data;
  },
  listSupervisors: async () => {
    const response = await apiClient.get('/api/employees/supervisors');
    return response.data;
  },
  getById: async (id) => {
    const response = await apiClient.get(`/api/employees/${id}`);
    return response.data;
  },
  create: async (data) => {
    const response = await apiClient.post('/api/employees/', data);
    return response.data;
  },
  updateStatus: async (id, status, reason) => {
    const payload = { status };
    if (reason) payload.reason = reason;
    const response = await apiClient.patch(`/api/employees/${id}/status`, payload);
    return response.data;
  },
  assign: async (id, data) => {
    const response = await apiClient.patch(`/api/employees/${id}/assign`, data);
    return response.data;
  },
  acknowledgeStandards: async (id) => {
    const response = await apiClient.post(`/api/employees/${id}/acknowledge-standards`);
    return response.data;
  },
};

// Evaluation & Scorecard API methods
export const evaluationApi = {
  getTenantAuditTrail: async () => {
    const response = await apiClient.get('/api/evaluations/audit-trail');
    return response.data;
  },
  getAuditTrailCsv: async () => {
    const response = await apiClient.get('/api/evaluations/audit-trail.csv', {
      responseType: 'blob',
    });
    return response.data;
  },
  getScorecard: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/scorecard`);
    return response.data;
  },
  getAuditTrail: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/audit-trail`);
    return response.data;
  },
  verifyAuditChain: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/audit-trail/verify`);
    return response.data;
  },
  listWeekly: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/weekly`);
    return response.data;
  },
  submitWeeklyRating: async (employeeId, data) => {
    const response = await apiClient.post(`/api/evaluations/${employeeId}/weekly`, data);
    return response.data;
  },
  getRiskExplanation: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/risk-explanation`);
    return response.data;
  },
  getTrend: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/trend`);
    return response.data;
  },
  getRegularization: async (employeeId) => {
    const response = await apiClient.get(
      `/api/evaluations/${employeeId}/regularization-recommendation`
    );
    return response.data;
  },
  generateRegularization: async (employeeId) => {
    const response = await apiClient.post(
      `/api/evaluations/${employeeId}/regularization-recommendation`
    );
    return response.data;
  },
  getReportHtml: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/report`, {
      responseType: 'text',
      headers: { Accept: 'text/html' },
    });
    return response.data;
  },
  getReportPdf: async (employeeId) => {
    const response = await apiClient.get(`/api/evaluations/${employeeId}/report.pdf`, {
      responseType: 'blob',
    });
    return response.data;
  },
};

// Reports API methods (persisted generated-report records)
export const reportApi = {
  list: async () => {
    const response = await apiClient.get('/api/reports');
    return response.data;
  },
  generate: async (employeeId, reportType = 'performance') => {
    const response = await apiClient.post('/api/reports', {
      employee_id: employeeId,
      report_type: reportType,
    });
    return response.data;
  },
  downloadPdf: async (reportId) => {
    const response = await apiClient.get(`/api/reports/${reportId}/pdf`, {
      responseType: 'blob',
    });
    return response.data;
  },
  remove: async (reportId) => {
    const response = await apiClient.delete(`/api/reports/${reportId}`);
    return response.data;
  },
};

// Interventions & Rollups API methods
export const interventionApi = {
  listPending: async () => {
    const response = await apiClient.get('/api/interventions/pending');
    return response.data;
  },
  listMine: async () => {
    const response = await apiClient.get('/api/interventions/mine');
    return response.data;
  },
  signOff: async (planId, approved) => {
    const response = await apiClient.post(`/api/interventions/${planId}/sign-off`, { approved });
    return response.data;
  },
  completePlan: async (planId) => {
    const response = await apiClient.post(`/api/interventions/${planId}/complete`);
    return response.data;
  },
  generateRollup: async (employeeId, monthNumber) => {
    const response = await apiClient.post(
      `/api/interventions/${employeeId}/monthly-rollup?month_number=${monthNumber}`
    );
    return response.data;
  },
  listSummaries: async () => {
    const response = await apiClient.get('/api/interventions/summaries');
    return response.data;
  },
  listMySummaries: async () => {
    const response = await apiClient.get('/api/interventions/summaries/mine');
    return response.data;
  },
  dispatchSummary: async (summaryId) => {
    const response = await apiClient.post(`/api/interventions/summaries/${summaryId}/dispatch`);
    return response.data;
  },
  acknowledgeSummary: async (summaryId) => {
    const response = await apiClient.post(`/api/interventions/summaries/${summaryId}/acknowledge`);
    return response.data;
  },
};

// Notifications API methods
export const notificationApi = {
  list: async (params = {}) => {
    const response = await apiClient.get('/api/notifications', { params });
    return response.data;
  },
  markRead: async (id) => {
    const response = await apiClient.post(`/api/notifications/${id}/read`);
    return response.data;
  },
  markAllRead: async () => {
    const response = await apiClient.post('/api/notifications/read-all');
    return response.data;
  },
};

// Admin User Management API methods
export const adminApi = {
  listUsers: async () => {
    const response = await apiClient.get('/api/admin/users');
    return response.data;
  },
  listOrganizations: async () => {
    const response = await apiClient.get('/api/admin/organizations');
    return response.data;
  },
  createUser: async (data) => {
    const response = await apiClient.post('/api/admin/users', data);
    return response.data;
  },
  updateStatus: async (userId, isActive) => {
    const response = await apiClient.patch(`/api/admin/users/${userId}/status`, { is_active: isActive });
    return response.data;
  },
  resetPassword: async (userId, password) => {
    const response = await apiClient.post(`/api/admin/users/${userId}/reset-password`, { password });
    return response.data;
  },
  listActivity: async (params = {}) => {
    const response = await apiClient.get('/api/admin/activity', { params });
    return response.data;
  },
  getSettings: async () => {
    const response = await apiClient.get('/api/admin/settings');
    return response.data;
  },
  getReportsOverview: async () => {
    const response = await apiClient.get('/api/admin/reports/overview');
    return response.data;
  },
};

export default apiClient;

