import React, { useState, useEffect, useRef } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext';
import { useTheme } from '../../context/ThemeContext';
import { Search, Settings, X, Bell, ArrowUp, ArrowDown, Sun, Moon, Monitor, PerformaMark } from '../icons';
import { commandNav } from '../../config/nav';
import { prefetchRoute } from '../../routes/loaders';
import { Modal } from '../ui';
import { BRAND } from '../../config/brand';

/* eslint-disable jsx-a11y/click-events-have-key-events, jsx-a11y/interactive-supports-focus --
   The palette implements the ARIA combobox/listbox activedescendant pattern: keyboard
   focus stays on the input and options are selected via aria-activedescendant, so the
   option elements are intentionally not focusable and carry no key handler. */

export default function CommandPalette({ isOpen, onClose }) {
  const [query, setQuery] = useState('');
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef(null);
  const navigate = useNavigate();
  const { user } = useAuth();
  const { setMode } = useTheme();

  const role = user?.role;

  // Base navigation commands based on role
  const getCommands = () => {
    const list = commandNav(role).map((item) => ({
      id: item.path,
      label: item.label,
      category: 'Navigation',
      icon: item.icon,
      action: () => navigate(item.path),
    }));

    // A Super Admin is outside the notification audience (it belongs to no
    // company), so the palette must not offer a screen the API refuses.
    if (role !== 'super_admin') {
      list.push({
        id: 'notifications',
        label: 'View Notifications',
        category: 'Navigation',
        icon: Bell,
        action: () => navigate('/notifications'),
      });
    }

    list.push(
      { id: 'settings', label: 'Platform & Profile Settings', category: 'Navigation', icon: Settings, action: () => navigate('/settings') },
      { id: 'mode-light', label: 'Light mode', category: 'Appearance', icon: Sun, action: () => setMode('light') },
      { id: 'mode-dark', label: 'Dark mode', category: 'Appearance', icon: Moon, action: () => setMode('dark') },
      { id: 'mode-system', label: 'System mode', category: 'Appearance', icon: Monitor, action: () => setMode('system') },
    );

    return list;
  };

  const allCommands = getCommands();
  const filtered = query.trim()
    ? allCommands.filter((c) => c.label.toLowerCase().includes(query.toLowerCase()) || c.category.toLowerCase().includes(query.toLowerCase()))
    : allCommands;

  // Auto-focus input on open
  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 50);
    }
  }, [isOpen]);

  // Keyboard navigation inside palette
  const handleKeyDown = (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (filtered.length > 0) {
        setSelectedIndex((prev) => (prev + 1) % filtered.length);
      }
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (filtered.length > 0) {
        setSelectedIndex((prev) => (prev - 1 + filtered.length) % filtered.length);
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (filtered[selectedIndex]) {
        filtered[selectedIndex].action();
        onClose();
      }
    } else if (e.key === 'Escape') {
      onClose();
    }
  };

  return (
    <Modal isOpen={isOpen} onClose={onClose} label="Command palette" maxWidth="max-w-xl" padded={false} panelClassName="overflow-hidden">
      <div>
        {/* Brand strip */}
        <div className="flex items-center gap-2 px-4 py-2.5 border-b border-line">
          <div className="w-6 h-6 rounded-nav bg-accent text-accent-foreground flex items-center justify-center">
            <PerformaMark className="w-3.5 h-3.5" />
          </div>
          <span className="font-semibold text-14 tracking-tight text-ink">{BRAND.name}</span>
        </div>

        {/* Search Input Bar */}
        <div className="relative flex items-center border-b border-line px-4">
          <Search className="w-5 h-5 text-ink-3 shrink-0" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded="true"
            aria-controls="command-listbox"
            aria-autocomplete="list"
            aria-activedescendant={
              filtered[selectedIndex] ? `command-option-${filtered[selectedIndex].id}` : undefined
            }
            value={query}
            onKeyDown={handleKeyDown}
            onChange={(e) => {
              setQuery(e.target.value);
              setSelectedIndex(0);
            }}
            placeholder="Type a command or search…"
            aria-label="Search commands"
            className="w-full h-14 px-3 bg-transparent text-ink placeholder:text-ink-3 text-14 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            aria-label="Close command palette"
            className="p-1 rounded-ctl text-ink-3 hover:text-ink hover:bg-hover transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Command list */}
        <div
          id="command-listbox"
          role="listbox"
          aria-label="Commands"
          className="max-h-[340px] overflow-y-auto p-2 space-y-1"
        >
          {filtered.length === 0 ? (
            <div className="py-8 text-center text-12 text-ink-3">
              No matching commands or pages found.
            </div>
          ) : (
            filtered.map((item, index) => {
              const Icon = item.icon;
              const isSelected = index === selectedIndex;
              return (
                <div
                  key={item.id}
                  id={`command-option-${item.id}`}
                  role="option"
                  aria-selected={isSelected}
                  onClick={() => {
                    item.action();
                    onClose();
                  }}
                  onMouseEnter={() => {
                    setSelectedIndex(index);
                    prefetchRoute(item.id);
                  }}
                  className={`flex items-center justify-between px-3 py-2.5 rounded-ctl cursor-pointer text-12 transition-colors ${
                    isSelected ? 'bg-hover text-ink font-medium' : 'text-ink-2 hover:bg-hover'
                  }`}
                >
                  <div className="flex items-center gap-3">
                    <Icon className="w-4 h-4 text-ink-3 shrink-0" />
                    <span>{item.label}</span>
                  </div>
                  <span className="font-num text-12 text-ink-3">
                    {item.category}
                  </span>
                </div>
              );
            })
          )}
        </div>

        {/* Footer shortcuts hint */}
        <div className="px-4 py-2 border-t border-line flex items-center justify-between text-12 text-ink-3 font-num bg-surface/30">
          <span className="inline-flex items-center gap-1">
            Navigate with
            <ArrowUp className="w-3 h-3" />
            <ArrowDown className="w-3 h-3" />
            · Press Enter to execute
          </span>
          <span>Esc to close</span>
        </div>
      </div>
    </Modal>
  );
}
