import React, { useEffect, useState } from 'react';
import { socket } from './socket';
import Icon from './Icon';
import WeightLevel from './WeightLevel';
import ModifierPopover, { ChoiceList } from './ModifierPopover';
import {
  EMPLOYER_IMPACT_CATEGORIES,
  EMPLOYER_IMPACT_CATEGORY_LABELS,
  EMPLOYER_IMPACT_CATEGORY_SHORT_LABELS,
  EMPLOYER_IMPACT_CATEGORY_SYMBOLS,
  type EmployerImpactCategory,
} from './EmployerImpactCategory';

/** A search modifier that's on (work arrangement, score weights, seniority, agencies, a hidden tag), shown as a removable chip in the bar. */
export interface SearchModifier {
  key: string;
  label: string;
  title?: string;
  icon?: string;
  /** A tag colour's swatch beside the label. */
  swatch?: string;
  /** A score weight, drawn before the label (2026-10-15): 0 a switch off, 1 a switch on, between them a half switch,
   *  over 1 its multiple ("2x"). */
  level?: number;
  removeLabel: string;
  onRemove: () => void;
  /** Its settings, shown under the bubble when it's clicked, above a Clear button (2026-10-17, ModifierPopover.tsx). */
  editor?: React.ReactNode;
  editorWidth?: number;
  /** False for a modifier at its defaults: no bubble, except while its settings are open (2026-10-17: "If I manually set
   *  all the settings to their default, the popover + bubble should stay until I click elsewhere"). */
  active?: boolean;
}

interface SearchTextEntryProps {
  onSearch?: (query: string) => void;
  onEmployerSelect?: (companyName: string) => void;
  className?: string;
  resultCount?: number;
  highlight?: boolean;
  initialQuery?: string;
  /** Cause chip shown inside the search bar; anchors the search to one impact cause. */
  selectedCategory?: EmployerImpactCategory | null;
  onCategoryChange?: (category: EmployerImpactCategory | null) => void;
  /** The other modifiers that are on (the owner's ask, 2026-10-10: "Show all applied search modifiers in the search bar"). */
  modifiers?: SearchModifier[];
  /** Job titles from the currently loaded results, offered as one-click searches when the field is empty. */
  suggestedJobTitles?: string[];
  totalJobsInDb?: number;
  /** false greys the field out and disables typing, suggestions and the "/" / Cmd+K shortcuts (e.g. outside Discover). */
  isEnabled?: boolean;
  /** 2026-10-15: shown in the popover under the field ("What are you prioritizing", PriorityToggles.tsx). */
  panelExtra?: React.ReactNode;
  /** 2026-10-16: the uploaded résumé's text; while the field is empty the popover offers searches built from it. */
  resumeText?: string;
}

interface SearchSuggestion {
  value: string;
  type: 'company' | 'job';
}


/** Prevents a panel button from stealing focus from the input, so clicking it never blurs/closes the panel. */
const keepInputFocused = (event: React.MouseEvent) => event.preventDefault();

const SearchTextEntry: React.FC<SearchTextEntryProps> = ({
  onSearch,
  onEmployerSelect,
  className = '',
  resultCount = 0,
  highlight = false,
  initialQuery = '',
  selectedCategory = null,
  modifiers = [],
  onCategoryChange = () => {},
  isEnabled = true,
  panelExtra,
}) => {
  const [searchQuery, setSearchQuery] = useState(initialQuery);
  const [isSearchHovered, setIsSearchHovered] = useState(false);
  const [suggestions, setSuggestions] = useState<SearchSuggestion[]>([]);
  const [isPanelOpen, setIsPanelOpen] = useState(false);
  // The bubble whose settings are open (2026-10-17: "if I click on any of the bubbles, it should show UI that allows me to
  // change the settings for that search modifier, or clear it"), and the bubble itself to place them under.
  const [editing, setEditing] = useState<{ key: string; anchor: HTMLElement } | null>(null);
  const shownModifiers = modifiers.filter((modifier) => modifier.active !== false || modifier.key === editing?.key);
  const toggleEditing = (key: string) => (event: React.MouseEvent<HTMLElement> | React.KeyboardEvent<HTMLElement>) => {
    if ((event.target as HTMLElement).closest('.search-tag__remove')) return;
    if (event.nativeEvent instanceof KeyboardEvent && event.nativeEvent.key !== 'Enter' && event.nativeEvent.key !== ' ') return;
    event.preventDefault();
    const anchor = event.currentTarget;
    setEditing((current) => (current?.key === key ? null : { key, anchor }));
  };
  const [isSuggestionLoading, setIsSuggestionLoading] = useState(false);
  const [highlightedSuggestionIndex, setHighlightedSuggestionIndex] = useState<number>(-1);
  const inputRef = React.useRef<HTMLInputElement | null>(null);
  const extraRef = React.useRef<HTMLDivElement | null>(null);
  const rootRef = React.useRef<HTMLDivElement | null>(null);
  const debounceTimerRef = React.useRef<number | null>(null);
  const requestIdRef = React.useRef(0);
  const skipNextSuggestionLookupRef = React.useRef(false);
  const blurCloseTimerRef = React.useRef<number | null>(null);

  const trimmedQuery = searchQuery.trim();
  const isBrowseMode = trimmedQuery.length === 0;

  // Cancels a pending "close after blur" timer, then opens/closes the panel. Every place that opens the
  // panel goes through this so a quick blur-then-refocus can never have the stale blur timer fire late
  // and close a panel that was just reopened (blur fires on mousedown, well before a click's own handler).
  const setPanelOpen = (next: boolean) => {
    if (blurCloseTimerRef.current !== null) {
      window.clearTimeout(blurCloseTimerRef.current);
      blurCloseTimerRef.current = null;
    }
    setIsPanelOpen(next);
  };

  useEffect(() => () => {
    if (blurCloseTimerRef.current !== null) {
      window.clearTimeout(blurCloseTimerRef.current);
    }
  }, []);

  React.useEffect(() => {
    skipNextSuggestionLookupRef.current = true;
    setSearchQuery(initialQuery);
  }, [initialQuery]);

  React.useEffect(() => {
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
    }

    if (skipNextSuggestionLookupRef.current) {
      skipNextSuggestionLookupRef.current = false;
      setIsSuggestionLoading(false);
      return;
    }

    if (trimmedQuery.length < 2) {
      setSuggestions([]);
      setHighlightedSuggestionIndex(-1);
      setIsSuggestionLoading(false);
      return;
    }

    setIsSuggestionLoading(true);
    debounceTimerRef.current = window.setTimeout(() => {
      const requestId = ++requestIdRef.current;
      socket.emit(
        'search:suggestions',
        { query: trimmedQuery, limit: 8 },
        (response: { suggestions?: SearchSuggestion[]; error?: string }) => {
          if (requestId !== requestIdRef.current) {
            return;
          }

          if (response?.error) {
            console.error('Failed to load search suggestions:', response.error);
            setSuggestions([]);
            setHighlightedSuggestionIndex(-1);
            setIsSuggestionLoading(false);
            return;
          }

          const nextSuggestions = Array.isArray(response?.suggestions) ? response.suggestions : [];
          setSuggestions(nextSuggestions);
          setHighlightedSuggestionIndex(nextSuggestions.length > 0 ? 0 : -1);
          setPanelOpen(true);
          setIsSuggestionLoading(false);
        },
      );
    }, 220);

    return () => {
      if (debounceTimerRef.current !== null) {
        window.clearTimeout(debounceTimerRef.current);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- keyed on the raw query text, not the derived trim
  }, [searchQuery]);

  // A press anywhere outside the search field and its panel closes the panel (round 13, 2026-12-11: "Clicking in an empty space doesn't close the
  // search dropdown"). Closing on blur alone missed presses that never moved focus away from the field.
  useEffect(() => {
    if (!isPanelOpen) {
      return;
    }
    const closeOnOutsidePress = (event: Event) => {
      const target = event.target;
      if (target instanceof Node && rootRef.current?.contains(target)) {
        return;
      }
      setPanelOpen(false);
      inputRef.current?.blur();
    };
    document.addEventListener('pointerdown', closeOnOutsidePress, true);
    return () => document.removeEventListener('pointerdown', closeOnOutsidePress, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- setPanelOpen only reads refs and a state setter
  }, [isPanelOpen]);

  // App-wide shortcut: "/" (when not already typing elsewhere) jumps into the search field (the owner, 2026-12-10: just "/").
  useEffect(() => {
    if (!isEnabled) {
      return;
    }

    const onKeyDown = (event: KeyboardEvent) => {
      const isSlashShortcut = event.key === '/' && !event.metaKey && !event.ctrlKey && !event.altKey;
      if (!isSlashShortcut) {
        return;
      }

      const target = event.target as HTMLElement | null;
      const isTypingElsewhere = Boolean(
        target && target !== inputRef.current
        && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.isContentEditable),
      );
      if (isTypingElsewhere) {
        return;
      }

      event.preventDefault();
      inputRef.current?.focus();
      inputRef.current?.select();
      setPanelOpen(true);
    };

    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isEnabled]);

  const handleSearch = () => {
    onSearch?.(searchQuery);
    setPanelOpen(false);
  };

  const clearSearch = () => {
    skipNextSuggestionLookupRef.current = true;
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    requestIdRef.current += 1;
    setSearchQuery('');
    setSuggestions([]);
    setHighlightedSuggestionIndex(-1);
    setIsSuggestionLoading(false);
    setPanelOpen(true);
    onSearch?.('');
    inputRef.current?.focus();
  };

  const selectSuggestion = (suggestion: SearchSuggestion) => {
    skipNextSuggestionLookupRef.current = true;
    if (debounceTimerRef.current !== null) {
      window.clearTimeout(debounceTimerRef.current);
      debounceTimerRef.current = null;
    }
    requestIdRef.current += 1;

    if (suggestion.type === 'company') {
      onEmployerSelect?.(suggestion.value);
    } else {
      setSearchQuery(suggestion.value);
      onSearch?.(suggestion.value);
    }
    setSuggestions([]);
    setHighlightedSuggestionIndex(-1);
    setIsSuggestionLoading(false);
    setPanelOpen(false);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (suggestions.length === 0) {
        return;
      }
      setPanelOpen(true);
      setHighlightedSuggestionIndex((prev) => (prev + 1) % suggestions.length);
      return;
    }

    if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (suggestions.length === 0) {
        return;
      }
      setPanelOpen(true);
      setHighlightedSuggestionIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
      return;
    }

    if (e.key === 'Escape') {
      setPanelOpen(false);
      inputRef.current?.blur();
      return;
    }

    if (e.key === 'Enter') {
      if (!isBrowseMode && isPanelOpen && highlightedSuggestionIndex >= 0 && highlightedSuggestionIndex < suggestions.length) {
        e.preventDefault();
        selectSuggestion(suggestions[highlightedSuggestionIndex]);
        return;
      }

      handleSearch();
    }
  };

  const handleInputBlur = (event?: React.FocusEvent) => {
    // Focus moving into the popover's sliders keeps it open (their own blur closes it, below).
    if (event?.relatedTarget instanceof Node && extraRef.current?.contains(event.relatedTarget)) return;
    blurCloseTimerRef.current = window.setTimeout(() => {
      blurCloseTimerRef.current = null;
      setIsPanelOpen(false);
    }, 180);
  };

  const toggleCategory = (category: EmployerImpactCategory) => {
    onCategoryChange(selectedCategory === category ? null : category);
  };

  return (
    <div ref={rootRef} className={['search-text-entry', className, highlight ? 'search-text-entry--highlight' : '', !isEnabled ? 'search-text-entry--disabled' : ''].filter(Boolean).join(' ')}>
      <div className="search-input-shell">
        <button
          type="button"
          onClick={handleSearch}
          className="search-button"
          aria-label="Search"
          disabled={!isEnabled}
          onMouseEnter={() => setIsSearchHovered(true)}
          onMouseLeave={() => setIsSearchHovered(false)}
        >
          <Icon name="search" />
        </button>

        {selectedCategory && (
          <span
            className={`search-tag search-tag--cause search-tag--${EMPLOYER_IMPACT_CATEGORY_SYMBOLS[selectedCategory].tone}${shownModifiers.length + 1 > 2 ? ' search-tag--compressed' : ''}`}
            tabIndex={0}
            role="button"
            aria-expanded={editing?.key === 'cause'}
            onClick={toggleEditing('cause')}
            onKeyDown={toggleEditing('cause')}
            title={EMPLOYER_IMPACT_CATEGORY_LABELS[selectedCategory]}
            aria-label={EMPLOYER_IMPACT_CATEGORY_SHORT_LABELS[selectedCategory]}
          >
            <Icon name={EMPLOYER_IMPACT_CATEGORY_SYMBOLS[selectedCategory].symbol} />
            <span className="search-tag__label">{EMPLOYER_IMPACT_CATEGORY_SHORT_LABELS[selectedCategory]}</span>
            <button
              type="button"
              className="search-tag__remove"
              disabled={!isEnabled}
              onMouseDown={keepInputFocused}
              onClick={() => { onCategoryChange(null); setEditing(null); }}
              aria-label={`Remove ${EMPLOYER_IMPACT_CATEGORY_SHORT_LABELS[selectedCategory]} filter`}
            >
              <Icon name="close" />
            </button>
          </span>
        )}

        {shownModifiers.length > 0 && (
          // Bubble compression (the owner, 2026-10-15): past two tags each shows only its marker; hovering or focusing one
          // opens its label and remove button.
          <span className={`search-modifiers${shownModifiers.length + (selectedCategory ? 1 : 0) > 2 ? ' search-modifiers--compressed' : ''}`}>
            {shownModifiers.map((modifier) => (
              <span
                key={modifier.key}
                className="search-tag search-tag--modifier"
                title={modifier.title}
                tabIndex={0}
                role="button"
                aria-label={modifier.label}
                aria-expanded={editing?.key === modifier.key}
                onClick={toggleEditing(modifier.key)}
                onKeyDown={toggleEditing(modifier.key)}
              >
                {modifier.level !== undefined
                  ? <WeightLevel level={modifier.level} />
                  : modifier.swatch
                  ? <span className={`sf-tag-filter-swatch sf-tag-filter-swatch--${modifier.swatch}`} aria-hidden="true" />
                  : modifier.icon && <Icon name={modifier.icon} />}
                <span className="search-tag__label">{modifier.label}</span>
                <button
                  type="button"
                  className="search-tag__remove"
                  disabled={!isEnabled}
                  onMouseDown={keepInputFocused}
                  // Back to its defaults, and its settings close with it (2026-10-17).
                  onClick={() => { modifier.onRemove(); setEditing(null); }}
                  aria-label={modifier.removeLabel}
                >
                  <Icon name="close" />
                </button>
              </span>
            ))}
          </span>
        )}

        {editing && (() => {
          const close = () => setEditing(null);
          if (editing.key === 'cause') {
            if (!selectedCategory) return null;
            return (
              <ModifierPopover anchor={editing.anchor} title="Cause" clearLabel="Clear" onClose={close} onClear={() => onCategoryChange(null)}>
                <ChoiceList
                  name="search-cause"
                  options={EMPLOYER_IMPACT_CATEGORIES.map((category) => ({ value: category, label: EMPLOYER_IMPACT_CATEGORY_LABELS[category] }))}
                  value={selectedCategory}
                  onChange={(category) => onCategoryChange(category)}
                />
              </ModifierPopover>
            );
          }
          const modifier = modifiers.find((entry) => entry.key === editing.key);
          if (!modifier) return null;
          return (
            <ModifierPopover
              anchor={editing.anchor}
              title={modifier.title ?? modifier.label}
              clearLabel="Clear"
              onClose={close}
              onClear={modifier.onRemove}
              width={modifier.editorWidth}
            >{modifier.editor}</ModifierPopover>
          );
        })()}

        <input
          ref={inputRef}
          type="text"
          value={searchQuery}
          onChange={(event) => {
            setSearchQuery(event.target.value);
            setPanelOpen(true);
          }}
          onKeyDown={handleKeyDown}
          onFocus={() => setPanelOpen(true)}
          onPointerDown={() => setPanelOpen(true)}
          onClick={() => setPanelOpen(true)}
          onBlur={handleInputBlur}
          placeholder="Job titles, tags, or keywords..."
          className="search-input"
          autoComplete="off"
          disabled={!isEnabled}
          role="combobox"
          aria-expanded={isPanelOpen}
          aria-autocomplete="list"
        />

        {trimmedQuery && (
          <button
            type="button"
            className="search-input-clear"
            onMouseDown={keepInputFocused}
            onClick={clearSearch}
            aria-label="Clear search text"
          >
            <Icon name="close" />
          </button>
        )}

        {isPanelOpen && (
          <div className="search-combo-panel" role="dialog" aria-label="Search filters and suggestions">
            {/* An empty field offers no suggestions (the owner, 2026-10-15: "pretty much useless"); the searches built from an uploaded
                résumé went too (round 10, 2026-12-11). */}
            {!isBrowseMode && trimmedQuery.length < 2 && (
              <div className="search-suggestions-state-message search-suggestions-state-message-emphasis">Type at least 2 characters</div>
            )}
            {!isBrowseMode && trimmedQuery.length >= 2 && isSuggestionLoading && (
              <div className="search-suggestions-state-message search-suggestions-state-message-emphasis">Searching suggestions...</div>
            )}
            {!isBrowseMode && trimmedQuery.length >= 2 && !isSuggestionLoading && suggestions.length > 0 && (
              <ul className="search-suggestions-menu">
                {suggestions.map((suggestion, index) => (
                  <li
                    key={`${suggestion.type}-${suggestion.value}-${index}`}
                    className={`search-suggestion-option ${highlightedSuggestionIndex === index ? ' search-suggestion-option--active' : ''}`}
                    onMouseEnter={() => setHighlightedSuggestionIndex(index)}
                    onMouseDown={keepInputFocused}
                    onClick={() => selectSuggestion(suggestion)}
                  >
                    <Icon name={suggestion.type === 'company' ? 'business' : 'work'} />
                    <span>{suggestion.value}</span>
                  </li>
                ))}
              </ul>
            )}
            {/* No "No suggestions" message when nothing matches (the owner, 2026-12-13): the panel simply shows its filters. */}

            {panelExtra && (
              // Clicking a button keeps the field focused, so the popover stays open. A slider must take the press to be
              // dragged (2026-10-17: kept from it, the sliders froze), so focus moves to it and the popover stays open
              // until focus leaves both the sliders and the field.
              <div
                ref={extraRef}
                className="search-combo-panel__extra"
                onMouseDown={(event) => { if (!(event.target instanceof HTMLInputElement || event.target instanceof HTMLSelectElement)) keepInputFocused(event); }}
                onBlur={(event) => {
                  const next = event.relatedTarget;
                  if (next instanceof Node && (event.currentTarget.contains(next) || next === inputRef.current)) return;
                  handleInputBlur();
                }}
              >{panelExtra}</div>
            )}

            <div className="search-combo-panel__pills">
              {EMPLOYER_IMPACT_CATEGORIES.map((category) => {
                const isSelected = selectedCategory === category;
                const { symbol, tone } = EMPLOYER_IMPACT_CATEGORY_SYMBOLS[category];
                return (
                  <button
                    key={category}
                    type="button"
                    className={`search-cause-pill search-cause-pill--${tone}${isSelected ? ' search-cause-pill--selected' : ''}`}
                    aria-pressed={isSelected}
                    title={EMPLOYER_IMPACT_CATEGORY_LABELS[category]}
                    onMouseDown={keepInputFocused}
                    onClick={() => toggleCategory(category)}
                  >
                    <Icon name={symbol} />
                    <span>{EMPLOYER_IMPACT_CATEGORY_SHORT_LABELS[category]}</span>
                    {isSelected && <Icon name="check" className="search-cause-pill__check" />}
                  </button>
                );
              })}
            </div>

            <div className="search-combo-panel__footer">
              <span>Press <kbd>/</kbd> anytime to search</span>
            </div>
          </div>
        )}
      </div>

      {isSearchHovered && !isPanelOpen && resultCount > 0 && (
        <div className="search-button-results-popover" role="status" aria-live="polite">
          {resultCount} results in search
        </div>
      )}
    </div>
  );
};

export default SearchTextEntry;
