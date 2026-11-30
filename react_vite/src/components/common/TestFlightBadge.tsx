import React from 'react';

/** Marks a generated test flight, which is scored like any contestant but is not a real one. */
const TestFlightBadge: React.FC<{ isTestFlight?: boolean }> = ({ isTestFlight }) =>
  isTestFlight ? (
    <span className="badge badge-warning badge-sm shrink-0 whitespace-nowrap" title="A generated test flight, not a real contestant">
      Test flight
    </span>
  ) : null;

export default TestFlightBadge;
