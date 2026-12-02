import React, { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { adminApi, getApiErrorMessage } from '../../api';
import { useAuth } from '../../context/AuthContext';
import { formatDate } from '../../utils/datetime';
import { getInitials } from '../../utils/format';
import Button from '../../components/ui/Button';
import Badge from '../../components/ui/Badge';
import Skeleton from '../../components/ui/Skeleton';
import StatBand from '../../components/ui/StatBand';
import Modal from '../../components/ui/Modal';
import TextField from '../../components/ui/TextField';
import Tabs from '../../components/ui/Tabs';
import Page from '../../components/ui/Page';
import GlideSelect from '../../components/ui/GlideSelect';
import Label from '../../components/ui/Label';
import Th from '../../components/ui/Th';
import ConfirmDialog from '../../components/ui/ConfirmDialog';
import { inputClass } from '../../components/ui/Field';
import { previewEmail } from '../../utils/accountEmail';
import {
  Users,
  UserPlus,
  UserX,
  UserCheck,
  Search,
  Check,
  X,
  AlertCircle,
  Building2,
} from '../../components/icons';

export default function UserManagement() {
  const { user: currentUser } = useAuth();
  // The platform-level Super Admin provisions each company's Admin
  // (ARCHITECTURE.md §6a-9). It shares this screen but owns no company itself, so
  // the role is fixed and the company is chosen per account.
  const isSuperAdmin = currentUser?.role === 'super_admin';
  const queryClient = useQueryClient();

  const [searchQuery, setSearchQuery] = useState('');
  const [selectedRole, setSelectedRole] = useState('all');
  const [sortKey, setSortKey] = useState('name');
  const [sortDir, setSortDir] = useState('asc');
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false);
  const [confirmAction, setConfirmAction] = useState(null);
  const [actionFeedback, setActionFeedback] = useState(null);
  const [inviteLink, setInviteLink] = useState('');

  // Fetch all users in organization
  const {
    data: users = [],
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ['admin-users'],
    queryFn: adminApi.listUsers,
  });

  // All tenants on the platform, for provisioning/assigning accounts.
  const { data: organizations = [] } = useQuery({
    queryKey: ['admin-organizations'],
    queryFn: adminApi.listOrganizations,
  });

  // Toggle user status mutation
  const statusMutation = useMutation({
    mutationFn: ({ userId, isActive }) => adminApi.updateStatus(userId, isActive),
    onSuccess: (updated) => {
      queryClient.invalidateQueries({ queryKey: ['admin-users'] });
      setActionFeedback({
        type: 'success',
        message: `Account for ${updated.full_name} is now ${updated.is_active ? 'active' : 'deactivated'}.`,
      });
      setTimeout(() => setActionFeedback(null), 4000);
    },
    onError: (err) => {
      setActionFeedback({
        type: 'error',
        message: getApiErrorMessage(err, 'Failed to update account status.'),
      });
    },
  });

  const onSort = (key) => {
    if (sortKey === key) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortKey(key);
      setSortDir(key === 'created' ? 'desc' : 'asc');
    }
  };

  // Filtered + sorted users
  const filteredUsers = useMemo(() => {
    const valueOf = (u) => {
      if (sortKey === 'role') return (u.role || '').toLowerCase();
      if (sortKey === 'org') return (u.organization_name || '').toLowerCase();
      if (sortKey === 'status') return u.is_active ? 1 : 0;
      if (sortKey === 'created') return u.created_at || '';
      return (u.full_name || '').toLowerCase();
    };
    const list = users.filter((u) => {
      const q = searchQuery.toLowerCase();
      const matchSearch =
        u.full_name?.toLowerCase().includes(q) ||
        u.email?.toLowerCase().includes(q) ||
        // The platform view searches by company too: there is no single tenant
        // to filter down to, so the label is the useful key.
        (isSuperAdmin && (u.organization_name || '').toLowerCase().includes(q));
      // 'active' / 'inactive' are status filters on the platform view only;
      // every other id is a role.
      const matchRole =
        selectedRole === 'all' ||
        (selectedRole === 'active' && u.is_active) ||
        (selectedRole === 'inactive' && !u.is_active) ||
        u.role === selectedRole;
      return matchSearch && matchRole;
    });
    return [...list].sort((a, b) => {
      const av = valueOf(a);
      const bv = valueOf(b);
      const r = av < bv ? -1 : av > bv ? 1 : 0;
      return sortDir === 'asc' ? r : -r;
    });
  }, [users, searchQuery, selectedRole, sortKey, sortDir, isSuperAdmin]);

  // Role counts
  const counts = useMemo(() => {
    return {
      all: users.length,
      admin: users.filter((u) => u.role === 'admin').length,
      active: users.filter((u) => u.is_active).length,
      inactive: users.filter((u) => !u.is_active).length,
      employer: users.filter((u) => u.role === 'employer').length,
      supervisor: users.filter((u) => u.role === 'supervisor').length,
      employee: users.filter((u) => u.role === 'probationary_employee').length,
    };
  }, [users]);

  const getRoleBadge = (role) => {
    switch (role) {
      case 'super_admin':
        return <Badge variant="hot">Super Admin</Badge>;
      case 'admin':
        return <Badge variant="hot">Admin</Badge>;
      case 'employer':
        return <Badge variant="accent">Employer</Badge>;
      case 'supervisor':
        return <Badge variant="ok">Supervisor</Badge>;
      case 'probationary_employee':
        return <Badge variant="neutral">Probationary</Badge>;
      default:
        return <Badge variant="neutral">{role}</Badge>;
    }
  };

  return (
    <Page
        kicker="IT & System Administration"
        title="Account Management"
        actions={
          <Button variant="primary" leftIcon={UserPlus} onClick={() => setIsCreateModalOpen(true)}>
            Create User Account
          </Button>
        }
    >

      {/* Action feedback toast */}
      {actionFeedback && (
        <div
          role="alert"
          className={`w-fit max-w-full p-3 rounded-ctl text-12 inline-flex items-center gap-2 border border-line animate-in fade-in duration-150 ${
            actionFeedback.type === 'error' ? 'bg-bad/8 text-bad' : 'bg-ok/8 text-ok'
          }`}
        >
          {actionFeedback.type === 'error' ? (
            <AlertCircle className="w-4 h-4 shrink-0" />
          ) : (
            <Check className="w-4 h-4 shrink-0" />
          )}
          <span>{actionFeedback.message}</span>
        </div>
      )}

      {inviteLink && (
        <div className="w-full p-3 rounded-ctl border border-line bg-hover text-12 text-ink-2">
          <div className="flex items-start justify-between gap-3">
            <span className="min-w-0">
              <span className="block text-ink font-medium">Invitation link</span>
              <span className="mt-1 block break-all font-num">{inviteLink}</span>
            </span>
            <span className="flex shrink-0 items-center gap-2">
              <Button
                variant="secondary"
                size="sm"
                onClick={() => navigator.clipboard?.writeText(inviteLink)}
              >
                Copy
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setInviteLink('')}>
                Dismiss
              </Button>
            </span>
          </div>
          <p className="mt-2 text-ink-3">
            Shown because EXPOSE_INVITE_LINK is enabled. Forward it to the recipient
            if email is not configured.
          </p>
        </div>
      )}

      {/* Metric strip — flat, hairline-divided */}
      <StatBand
        cells={
          isSuperAdmin
            ? [
                { label: 'Accounts', value: counts.all, caption: 'Across all companies' },
                {
                  label: 'Companies',
                  value: organizations.length,
                  caption: 'Labelled on accounts',
                },
                { label: 'Active', value: counts.active, caption: 'Can sign in' },
                { label: 'Deactivated', value: counts.inactive, caption: 'Access revoked' },
              ]
            : [
                { label: 'Total accounts', value: counts.all, caption: 'Across the tenant' },
                { label: 'Employers', value: counts.employer, caption: 'Operational oversight' },
                { label: 'Supervisors', value: counts.supervisor, caption: 'Weekly ratings' },
                { label: 'Probationary staff', value: counts.employee, caption: 'In probation' },
              ]
        }
      />

      {/* Filter and Search Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        {/* Role Filters */}
        <Tabs
          ariaLabel="Filter by role"
          value={selectedRole}
          onChange={setSelectedRole}
          tabs={
            isSuperAdmin
              ? [
                  { id: 'all', label: 'All', count: counts.all },
                  { id: 'admin', label: 'Admins', count: counts.admin },
                  { id: 'active', label: 'Active', count: counts.active },
                  { id: 'inactive', label: 'Deactivated', count: counts.inactive },
                ]
              : [
                  { id: 'all', label: 'All', count: counts.all },
                  { id: 'employer', label: 'Employers', count: counts.employer },
                  { id: 'supervisor', label: 'Supervisors', count: counts.supervisor },
                  {
                    id: 'probationary_employee',
                    label: 'Probationary',
                    count: counts.employee,
                  },
                ]
          }
        />

        {/* Search Input */}
        <div className="relative w-full sm:w-64 min-w-0">
          <Search className="w-4 h-4 text-ink-3 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            placeholder={
              isSuperAdmin ? 'Search name, ID or company…' : 'Search by name or email…'
            }
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            aria-label="Search users"
            className={`${inputClass} pl-9`}
          />
        </div>
      </div>

      {/* Accounts Table */}
      <section aria-label="Accounts">
        {/* Mobile & Tablet stacked cards (< lg) */}
        <div className="lg:hidden divide-y divide-line">
          {isLoading ? (
            Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="p-4 space-y-3 animate-pulse">
                <Skeleton className="h-4 w-40" />
                <Skeleton className="h-3 w-28" />
              </div>
            ))
          ) : isError ? (
            <div className="p-6 text-center text-bad text-12">
              {getApiErrorMessage(error, 'Failed to load user accounts.')}
            </div>
          ) : filteredUsers.length === 0 ? (
            <div className="p-8 text-center text-ink-3 text-12">
              No accounts found matching your filters.
            </div>
          ) : (
            filteredUsers.map((u) => {
              const isCurrent = u.id === currentUser?.id;
              return (
                <div key={u.id} className="p-4 flex flex-col gap-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-2.5 min-w-0">
                      <div
                        className="w-8 h-8 rounded-full bg-accent/15 border border-accent/20 text-accent font-semibold text-12 flex items-center justify-center shrink-0"
                        title={u.full_name}
                      >
                        {getInitials(u.full_name)}
                      </div>
                      <div className="min-w-0">
                        <div className="font-semibold text-14 text-ink flex items-center gap-1.5 truncate">
                          <span className="truncate">{u.full_name}</span>
                          {isCurrent && (
                            <span className="font-num text-12 text-accent font-normal shrink-0">
                              (You)
                            </span>
                          )}
                        </div>
                        <span className="text-12 text-ink-3 font-num truncate block">
                          {u.email}
                        </span>
                        <span className="text-12 text-ink-3 truncate block">
                          {u.organization_name || u.organization_id}
                        </span>
                      </div>
                    </div>
                    <div className="shrink-0">
                      {getRoleBadge(u.role)}
                    </div>
                  </div>

                  <div className="flex items-center justify-between text-14 pt-1 border-t border-line/60">
                    <div className="flex items-center gap-1.5 font-medium">
                      <span className={u.is_active ? 'text-good' : 'text-ink-3'}>
                        {u.is_active ? 'Active' : 'Deactivated'}
                      </span>
                      <span className="text-ink-3 font-num text-12 ml-1">
                        · {u.created_at ? formatDate(u.created_at) : '—'}
                      </span>
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      {!isCurrent && (
                        <Button
                          variant={u.is_active ? 'ghost' : 'secondary'}
                          size="sm"
                          leftIcon={u.is_active ? UserX : UserCheck}
                          onClick={() => setConfirmAction({ kind: 'status', user: u })}
                          isLoading={statusMutation.isPending}
                          className={`h-7 px-2 text-12 ${
                            u.is_active ? 'text-bad hover:bg-bad/10' : 'text-good hover:bg-good/10'
                          }`}
                          title={u.is_active ? 'Deactivate account' : 'Reactivate account'}
                        >
                          {u.is_active ? 'Deactivate' : 'Reactivate'}
                        </Button>
                      )}
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Desktop: table (>= lg) */}
        <div className="hidden lg:block overflow-x-auto">
          <table className="w-full text-left border-collapse text-14">
            <caption className="sr-only">User accounts</caption>
            <thead>
              <tr className="border-b border-line">
                <Th sortKey="name" activeKey={sortKey} dir={sortDir} onSort={onSort} className="py-3 px-4">User</Th>
                <Th sortKey="role" activeKey={sortKey} dir={sortDir} onSort={onSort} className="py-3 px-4">Role</Th>
                <Th sortKey="org" activeKey={sortKey} dir={sortDir} onSort={onSort} className="py-3 px-4">{isSuperAdmin ? 'Company' : 'Organization'}</Th>
                <Th sortKey="status" activeKey={sortKey} dir={sortDir} onSort={onSort} className="py-3 px-4">Status</Th>
                <Th sortKey="created" activeKey={sortKey} dir={sortDir} onSort={onSort} className="py-3 px-4">Created Date</Th>
                <Th align="right" className="py-3 px-4">Actions</Th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {isLoading ? (
                Array.from({ length: 5 }).map((_, i) => (
                  <tr key={i} className="animate-pulse">
                    <td className="py-3 px-4"><Skeleton className="h-4 w-40" /></td>
                    <td className="py-3 px-4"><Skeleton className="h-5 w-20 rounded-full" /></td>
                    <td className="py-3 px-4"><Skeleton className="h-4 w-16" /></td>
                    <td className="py-3 px-4"><Skeleton className="h-4 w-24" /></td>
                    <td className="py-3 px-4 text-right"><Skeleton className="h-7 w-28 ml-auto" /></td>
                  </tr>
                ))
              ) : isError ? (
                <tr>
                  <td colSpan="6" className="py-8 text-center text-bad">
                    {getApiErrorMessage(error, 'Failed to load user accounts.')}
                  </td>
                </tr>
              ) : filteredUsers.length === 0 ? (
                <tr>
                  <td colSpan="6" className="py-12 text-center text-ink-3">
                    No accounts found matching your filters.
                  </td>
                </tr>
              ) : (
                filteredUsers.map((u) => {
                  const isCurrent = u.id === currentUser?.id;
                  return (
                    <tr
                      key={u.id}
                      className="hover:bg-hover/50 transition-colors"
                    >
                      {/* User Info */}
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-2">
                          <div
                            className="w-8 h-8 rounded-full bg-accent/15 border border-accent/20 text-accent font-semibold text-12 flex items-center justify-center shrink-0"
                            title={u.full_name}
                          >
                            {getInitials(u.full_name)}
                          </div>
                          <div className="min-w-0">
                            <div className="font-semibold text-ink flex items-center gap-1.5">
                              <span className="truncate">{u.full_name}</span>
                              {isCurrent && (
                                <span className="font-num text-12 text-accent font-normal">
                                  (You)
                                </span>
                              )}
                            </div>
                            <span className="text-12 text-ink-3 font-num truncate block">
                              {u.email}
                            </span>
                          </div>
                        </div>
                      </td>

                      {/* Role Badge */}
                      <td className="py-3 px-4">
                        {getRoleBadge(u.role)}
                      </td>

                      {/* Organization */}
                      <td className="py-3 px-4 text-ink-2">
                        <span className="truncate block max-w-[160px]">
                          {u.organization_name || u.organization_id}
                        </span>
                      </td>

                      {/* Active Status */}
                      <td className="py-3 px-4">
                        <span className={`font-medium ${u.is_active ? 'text-good' : 'text-ink-3'}`}>
                          {u.is_active ? 'Active' : 'Deactivated'}
                        </span>
                      </td>

                      {/* Created At */}
                      <td className="py-3 px-4 text-ink-3 font-num text-12">
                        {u.created_at ? formatDate(u.created_at) : '—'}
                      </td>

                      {/* Actions */}
                      <td className="py-3 px-4 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {!isCurrent && (
                            <Button
                              variant={u.is_active ? 'ghost' : 'secondary'}
                              size="sm"
                              leftIcon={u.is_active ? UserX : UserCheck}
                              onClick={() => setConfirmAction({ kind: 'status', user: u })}
                              isLoading={statusMutation.isPending}
                              className={`h-7 px-2 text-12 ${
                                u.is_active ? 'text-bad hover:bg-bad/10' : 'text-good hover:bg-good/10'
                              }`}
                              title={u.is_active ? 'Deactivate account' : 'Reactivate account'}
                            >
                              {u.is_active ? 'Deactivate' : 'Reactivate'}
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </section>

      {/* Modal 1: Create User Account */}
      {isCreateModalOpen && (
        <CreateUserModal
          organizations={organizations}
          isSuperAdmin={isSuperAdmin}
          defaultOrganizationId={currentUser?.organization_id}
          onClose={() => setIsCreateModalOpen(false)}
          onSuccess={(newUser) => {
            queryClient.invalidateQueries({ queryKey: ['admin-users'] });
            setIsCreateModalOpen(false);
            setInviteLink(newUser.invite_link || '');
            setActionFeedback({
              type: 'success',
              message: `Created ${newUser.role} account for ${newUser.full_name}. Sign-in ID ${newUser.email}; set-password link sent to ${newUser.contact_email || newUser.email}.`,
            });
            setTimeout(() => setActionFeedback(null), 5000);
          }}
        />
      )}

      {/* Confirmation for consequential row actions */}
      <ConfirmDialog
        isOpen={!!confirmAction}
        onClose={() => setConfirmAction(null)}
        onConfirm={() => {
          if (!confirmAction) return;
          statusMutation.mutate({
            userId: confirmAction.user.id,
            isActive: !confirmAction.user.is_active,
          });
          setConfirmAction(null);
        }}
        title={
          confirmAction?.user.is_active ? 'Deactivate account?' : 'Reactivate account?'
        }
        confirmLabel={confirmAction?.user.is_active ? 'Deactivate' : 'Reactivate'}
        variant={confirmAction?.user.is_active ? 'danger' : 'primary'}
        isLoading={statusMutation.isPending}
      >
        {confirmAction ? (
          confirmAction.user.is_active ? (
            <p>
              Deactivating <b className="text-ink">{confirmAction.user.full_name}</b> blocks
              their sign-in immediately. You can reactivate them later.
            </p>
          ) : (
            <p>
              Reactivating <b className="text-ink">{confirmAction.user.full_name}</b> restores
              their sign-in access.
            </p>
          )
        ) : null}
      </ConfirmDialog>
    </Page>
  );
}

// -----------------------------------------------------------------------------
// Create User Modal Component
// -----------------------------------------------------------------------------
function CreateUserModal({ organizations = [], isSuperAdmin = false, defaultOrganizationId, onClose, onSuccess }) {
  const [firstName, setFirstName] = useState('');
  const [middleName, setMiddleName] = useState('');
  const [lastName, setLastName] = useState('');
  const [contactEmail, setContactEmail] = useState('');
  // A Super Admin can only create a company's Admin; its own role is always admin.
  const [role, setRole] = useState(isSuperAdmin ? 'admin' : 'employer');
  const [jobTitle, setJobTitle] = useState('');
  const [department, setDepartment] = useState('');
  const [orgSelection, setOrgSelection] = useState(
    isSuperAdmin ? '__new__' : defaultOrganizationId || '__default__'
  );
  const [newOrgName, setNewOrgName] = useState('');
  const [error, setError] = useState(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // The generated-address domain comes from the backend so the preview cannot
  // drift from what the server actually uses. That endpoint is Admin-only, so a
  // Super Admin skips it and the preview uses the same default domain.
  const { data: settings } = useQuery({
    queryKey: ['admin-settings'],
    queryFn: adminApi.getSettings,
    staleTime: 5 * 60 * 1000,
    enabled: !isSuperAdmin,
  });
  const emailPreview = previewEmail(
    firstName.trim(),
    lastName.trim(),
    settings?.account_email_domain
  );

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!firstName.trim() || !middleName.trim() || !lastName.trim()) {
      setError('First name, middle name and last name are all required.');
      return;
    }
    if (!contactEmail.trim()) {
      setError('A contact email is required to deliver the temporary password.');
      return;
    }
    if (role === 'probationary_employee' && (!jobTitle.trim() || !department.trim())) {
      setError('Job title and department are required for an employee account.');
      return;
    }

    let organizationName;
    if (isSuperAdmin) {
      // A Super Admin has no tenant of its own, so the company is typed, not picked.
      if (!newOrgName.trim()) {
        setError('Enter the company this admin runs.');
        return;
      }
      organizationName = newOrgName.trim();
    } else if (orgSelection === '__default__') {
      // Keep the Admin's own tenant; the API already treats a blank name that way.
      organizationName = undefined;
    } else if (orgSelection === '__new__') {
      if (!newOrgName.trim()) {
        setError('Enter a name for the new organization.');
        return;
      }
      organizationName = newOrgName.trim();
    } else {
      organizationName = organizations.find((o) => o.slug === orgSelection)?.name;
    }

    try {
      setIsSubmitting(true);
      setError(null);
      const newUser = await adminApi.createUser({
        first_name: firstName.trim(),
        middle_name: middleName.trim(),
        last_name: lastName.trim(),
        contact_email: contactEmail.trim().toLowerCase(),
        role,
        organization_name: organizationName,
        ...(role === 'probationary_employee'
          ? {
              job_title: jobTitle.trim(),
              department: department.trim(),
            }
          : {}),
      });
      onSuccess(newUser);
    } catch (err) {
      setError(getApiErrorMessage(err, 'Failed to create user account.'));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Modal isOpen onClose={onClose} labelledBy="create-user-title" maxWidth="max-w-md">
        <div className="flex items-center justify-between pb-3 border-b border-line">
          <div>
            <h2 id="create-user-title" className="text-16 font-semibold text-ink">Create User Account</h2>
            <p className="text-12 text-ink-3">Provision credentials and assign system role</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-ctl text-ink-3 hover:text-ink hover:bg-hover transition-colors"
            aria-label="Close"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-ctl bg-bad/8 border border-line text-bad text-12 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

                <form onSubmit={handleSubmit} className="space-y-4 text-14">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <TextField
              id="m_first_name"
              label="First Name *"
              type="text"
              required
              autoComplete="given-name"
              placeholder="Maria"
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
            />
            <TextField
              id="m_middle_name"
              label="Middle Name *"
              type="text"
              required
              autoComplete="additional-name"
              placeholder="Reyes"
              value={middleName}
              onChange={(e) => setMiddleName(e.target.value)}
            />
            <TextField
              id="m_last_name"
              label="Last Name *"
              type="text"
              required
              autoComplete="family-name"
              placeholder="Santos"
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
            />
          </div>

          <div className="rounded-ctl border border-line bg-hover px-3 py-2">
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-12 text-ink-3 shrink-0">Sign-in ID</span>
              <span
                className="min-w-0 truncate font-num text-12 text-ink"
                title={emailPreview}
              >
                {emailPreview}
              </span>
            </div>
            <p className="mt-1 text-12 text-ink-3">
              The username for signing in — not a mailbox. Generated from the name;
              a number is added if it is already taken.
            </p>
          </div>

          <TextField
            id="m_contact_email"
            label="Contact Email *"
            type="email"
            required
            placeholder="name@company.com"
            value={contactEmail}
            onChange={(e) => setContactEmail(e.target.value)}
            className="[&_input]:font-num"
          />
          <p className="text-12 text-ink-3 -mt-2">
            The set-password link is sent here. The administrator never sets or
            sees the password.
          </p>

          {isSuperAdmin ? (
            <div>
              <div className="block text-ink-2 font-medium mb-1.5">Assigned System Role *</div>
              <div className="p-3 rounded-ctl border border-accent bg-accent/8">
                <div className="font-semibold text-accent">Admin</div>
                <div className="text-14 text-ink-3 mt-0.5">Runs one company</div>
              </div>
              <p className="text-12 text-ink-3 mt-1.5">
                The Admin then creates the employer, supervisor and employee accounts for that
                company.
              </p>
            </div>
          ) : (
          <div>
            <div id="role-group-label" className="block text-ink-2 font-medium mb-1.5">
              Assigned System Role *
            </div>
            <div
              role="radiogroup"
              aria-labelledby="role-group-label"
              className="grid grid-cols-3 gap-2"
            >
              <button
                type="button"
                role="radio"
                aria-checked={role === 'employer'}
                onClick={() => setRole('employer')}
                className={`p-3 rounded-ctl border text-center transition-colors ${
                  role === 'employer'
                    ? 'border-accent bg-accent/8 text-accent font-semibold'
                    : 'border-line text-ink-2 hover:bg-hover'
                }`}
              >
                <div className="font-semibold">Employer</div>
                        <div className="text-14 text-ink-3 mt-0.5">Business Owner</div>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={role === 'supervisor'}
                onClick={() => setRole('supervisor')}
                className={`p-3 rounded-ctl border text-center transition-colors ${
                  role === 'supervisor'
                    ? 'border-accent bg-accent/8 text-accent font-semibold'
                    : 'border-line text-ink-2 hover:bg-hover'
                }`}
              >
                <div className="font-semibold">Supervisor</div>
                        <div className="text-14 text-ink-3 mt-0.5">Rating Evaluator</div>
              </button>

              <button
                type="button"
                role="radio"
                aria-checked={role === 'probationary_employee'}
                onClick={() => setRole('probationary_employee')}
                className={`p-3 rounded-ctl border text-center transition-colors ${
                  role === 'probationary_employee'
                    ? 'border-accent bg-accent/8 text-accent font-semibold'
                    : 'border-line text-ink-2 hover:bg-hover'
                }`}
              >
                <div className="font-semibold">Employee</div>
                        <div className="text-14 text-ink-3 mt-0.5">Probationary Staff</div>
              </button>
            </div>
          </div>
          )}

          {isSuperAdmin ? (
            <div>
              <TextField
                id="m_company"
                label="Company *"
                type="text"
                required
                placeholder="e.g. Northwind Logistics Inc."
                value={newOrgName}
                onChange={(e) => setNewOrgName(e.target.value)}
              />
              <p className="mt-1.5 text-12 text-ink-3">
                The company this Admin runs. A new company is created if the name does not exist
                yet.
              </p>
            </div>
          ) : (
            <>
              <div>
                <Label htmlFor="m_org">Organization / Tenant</Label>
                <GlideSelect
                  id="m_org"
                  className="glide-select--field"
                  ariaLabel="Organization / Tenant"
                  value={orgSelection}
                  onChange={(value) => setOrgSelection(value)}
                  options={[
                    {
                      value: '__default__',
                      label: `Keep my organization${
                        organizations.find((o) => o.slug === defaultOrganizationId)?.name
                          ? ` (${organizations.find((o) => o.slug === defaultOrganizationId).name})`
                          : ''
                      }`,
                    },
                    ...organizations.map((o) => ({ value: o.slug, label: o.name })),
                    { value: '__new__', label: '+ New organization…' },
                  ]}
                />
                <p className="text-12 text-ink-3 mt-1.5">
                  Optional. Keep your own tenant, or place the account in another one.
                </p>
              </div>

              {orgSelection === '__new__' && (
                <TextField
                  id="m_new_org"
                  label="New Organization Name *"
                  type="text"
                  required
                  placeholder="e.g. Small Steps Learning Center"
                  value={newOrgName}
                  onChange={(e) => setNewOrgName(e.target.value)}
                />
              )}
            </>
          )}

          {role === 'probationary_employee' && (
            <div className="space-y-3 p-3 rounded-ctl bg-hover border border-line">
              <p className="text-12 text-ink-3">
                The profile is created with the account and starts as pending. The employer
                sets the start date and supervisor, which starts the 180-day clock.
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <TextField
                  id="m_job"
                  label="Job title *"
                  type="text"
                  required
                  placeholder="e.g. Support Associate"
                  value={jobTitle}
                  onChange={(e) => setJobTitle(e.target.value)}
                />
                <TextField
                  id="m_dept"
                  label="Department *"
                  type="text"
                  required
                  placeholder="e.g. Operations"
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                />
              </div>
            </div>
          )}

          <div className="pt-3 border-t border-line flex justify-end gap-2">
            <Button variant="ghost" onClick={onClose} disabled={isSubmitting}>
              Cancel
            </Button>
            <Button variant="primary" type="submit" isLoading={isSubmitting}>
              Create Account
            </Button>
          </div>
        </form>
    </Modal>
  );
}
