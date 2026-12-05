import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import ScheduleFlightSkeleton, { ScheduleFlightSkeletonCard } from './ScheduleFlightSkeleton';

describe('ScheduleFlightSkeleton', () => {
    it('shows the heading and placeholders for the form, and no navigation chrome', () => {
        const html = renderToStaticMarkup(<ScheduleFlightSkeleton />);
        expect(html).toContain('Book start time');
        expect(html).toContain('skeleton');
        expect(html).not.toContain('<nav');
        expect(html).not.toContain('<a ');
        expect(html).not.toContain('<button');
    });

    it('keeps the card and shows the known heading while the team prefill loads', () => {
        const html = renderToStaticMarkup(<ScheduleFlightSkeletonCard title="Book start time for Task 1 in Spring Cup" />);
        expect(html).toContain('Book start time for Task 1 in Spring Cup');
        expect(html).toContain('card-body');
        expect(html).toContain('skeleton');
    });
});
