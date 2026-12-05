import React from 'react';

// The booking form's card while data loads: the heading as far as it is known and DaisyUI skeletons where the form goes.
// It has no navigation or other chrome, so it is as quiet as the real form when the page is opened inside the app.
export const ScheduleFlightSkeletonCard: React.FC<{ title?: string }> = ({ title = 'Book start time' }) => (
    <div className="card bg-base-100 shadow-xl max-w-2xl mx-auto" data-testid="schedule-flight-skeleton" aria-busy="true">
        <div className="card-body">
            <h2 className="card-title">{title}</h2>
            <div className="skeleton h-4 w-3/4" />
            <div className="space-y-4 mt-2">
                <div className="skeleton h-4 w-1/3" />
                <div className="skeleton h-10 w-full" />
                <div className="skeleton h-4 w-1/3" />
                <div className="skeleton h-10 w-full" />
                <div className="skeleton h-10 w-40" />
            </div>
            <span className="sr-only" role="status">Loading registration data...</span>
        </div>
    </div>
);

// The booking page's frame while its data loads: the same wrapper as the loaded page.
const ScheduleFlightSkeleton: React.FC = () => (
    <div className="min-h-screen bg-base-200 p-4 md:p-8">
        <div className="max-w-4xl mx-auto">
            <ScheduleFlightSkeletonCard />
        </div>
    </div>
);

export default ScheduleFlightSkeleton;
