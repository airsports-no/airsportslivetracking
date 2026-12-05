import React from 'react';

// The booking page's frame while its data loads: the same wrapper and card as the loaded page, the heading as far as it is
// known, and DaisyUI skeletons where the form goes. It adds no navigation or other chrome, so it is as quiet as the real
// page when the page is opened inside the app.
const ScheduleFlightSkeleton: React.FC = () => (
    <div className="min-h-screen bg-base-200 p-4 md:p-8" data-testid="schedule-flight-skeleton" aria-busy="true">
        <div className="max-w-4xl mx-auto">
            <div className="card bg-base-100 shadow-xl max-w-2xl mx-auto">
                <div className="card-body">
                    <h2 className="card-title">Book start time</h2>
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
        </div>
    </div>
);

export default ScheduleFlightSkeleton;
