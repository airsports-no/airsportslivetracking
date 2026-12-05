import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import ScheduleFlightSkeleton from './ScheduleFlightSkeleton';

describe('ScheduleFlightSkeleton', () => {
    it('shows the heading and placeholders for the form, and no navigation chrome', () => {
        const html = renderToStaticMarkup(<ScheduleFlightSkeleton />);
        expect(html).toContain('Book start time');
        expect(html).toContain('skeleton');
        expect(html).not.toContain('<nav');
        expect(html).not.toContain('<a ');
        expect(html).not.toContain('<button');
    });
});
