import type { InningsNumber, Match } from '../../types/match';
import { cn } from '../../lib/utils';

/** Switches between the innings of a match. Shows nothing when only one can be replayed. */
export function InningsSelector({
  match,
  selected,
  onSelect,
}: {
  match: Match;
  selected: InningsNumber;
  onSelect: (innings: InningsNumber) => void;
}) {
  if (match.available_innings.length < 2) return null;

  return (
    <div role="group" aria-label="Innings" className="inline-flex flex-wrap rounded-md border border-border bg-background p-0.5">
      {match.available_innings.map((innings) => (
        <button
          key={innings}
          type="button"
          aria-pressed={selected === innings}
          onClick={() => onSelect(innings)}
          className={cn(
            'rounded-sm px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
            selected === innings ? 'bg-surface-2 text-foreground' : 'text-muted-foreground hover:text-foreground'
          )}
        >
          {innings === 1 ? '1st' : '2nd'} innings: {match.teams[innings - 1].name}
        </button>
      ))}
    </div>
  );
}
