type TaskRef = { pk: number; name: string; contestant_count?: number; flown_contestants_count?: number };

/** The scheduling step: done as soon as any task has a flight, and which tasks still have none. */
export const schedulingStep = (tasks: TaskRef[]) => {
    const hasFlights = (task: TaskRef) => (task.contestant_count ?? 0) > 0 || (task.flown_contestants_count ?? 0) > 0;
    return { done: tasks.some(hasFlights), withoutFlights: tasks.filter((task) => !hasFlights(task)) };
};

