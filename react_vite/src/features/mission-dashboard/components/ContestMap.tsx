import React, { useEffect, useRef } from 'react';
import L from 'leaflet';
import { Contest } from '../types';
import { useNavigate } from 'react-router-dom';
import useLeafletMap from '../../../hooks/useLeafletMap';
import { locatedContests } from '../contestLocation';

interface ContestMapProps {
    contests: Contest[];
    onBoundsChanged: (bounds: L.LatLngBounds) => void;
    minZoom?: number;
    onInteraction: () => void;
}

// A share of the window, so that on a short one the list under the tabs keeps room: a third of the height, 200 to 400 px
const MAP_HEIGHT = 'clamp(200px, 33vh, 400px)';

const ContestMap: React.FC<ContestMapProps> = ({ contests, onBoundsChanged, minZoom, onInteraction }) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const map = useLeafletMap(containerRef, {
        initialCenter: [20, 0], // Default to global view
        initialZoom: minZoom ? Math.max(1, minZoom) : 1,
        zoomControl: false,
        minZoom: minZoom,
    });
    const wasHidden = useRef(false);
    // Set while the map moves itself to the contests: those moves fire zoomstart too, but are not the user's
    const movingProgrammatically = useRef(false);
    const showContests = (target: L.Map, located: { position: [number, number] }[]) => {
        movingProgrammatically.current = true;
        try {
            if (located.length === 1) {
                target.setView(located[0].position, 13, { animate: false });
            } else if (located.length > 1) {
                target.fitBounds(L.latLngBounds(located.map(c => c.position)), { padding: [50, 50], animate: false });
            }
        } finally {
            movingProgrammatically.current = false;
        }
    };
    const navigate = useNavigate();

    useEffect(() => {
        if (!map) return;

        // Clear existing markers
        map.eachLayer(layer => {
            if (layer instanceof L.Marker) {
                map.removeLayer(layer);
            }
        });

        const validContests = locatedContests(contests);
        
        map.invalidateSize();

        showContests(map, validContests);

        validContests.forEach(({ contest, position }) => {
            const marker = L.marker(position).addTo(map);
            marker.bindPopup(`<b>${contest.name}</b>`).on('click', () => {
                navigate(`/mission-dashboard/${contest.id}`);
            });
        });

    }, [contests, navigate, map]);

    useEffect(() => {
        if (!map || !onBoundsChanged) return;

        const handleMapChange = () => {
            onBoundsChanged(map.getBounds());
        };

        map.on('moveend', handleMapChange);
        map.on('zoomend', handleMapChange);

        return () => {
            map.off('moveend', handleMapChange);
            map.off('zoomend', handleMapChange);
        };
    }, [map, onBoundsChanged]);

    useEffect(() => {
        if (!map || !onInteraction) return;

        const handleFirstInteraction = () => {
            if (movingProgrammatically.current) return;
            onInteraction();
            map.off('mousedown', handleFirstInteraction);
            map.off('zoomstart', handleFirstInteraction);
        };

        map.on('mousedown', handleFirstInteraction);
        map.on('zoomstart', handleFirstInteraction);

        return () => {
            map.off('mousedown', handleFirstInteraction);
            map.off('zoomstart', handleFirstInteraction);
        };
    }, [map, onInteraction]);

    useEffect(() => {
        if (!map || !containerRef.current) return;

        const resizeObserver = new ResizeObserver((entries) => {
            for (const entry of entries) {
                const { width, height } = entry.contentRect;
                if (width === 0 && height === 0) {
                    wasHidden.current = true;
                    if (onBoundsChanged) {
                        onBoundsChanged(null);
                    }
                } else {
                    map.invalidateSize();
                    if (wasHidden.current) {
                        wasHidden.current = false;
                        const validContests = locatedContests(contests);
                        showContests(map, validContests);
                    }
                }
            }
        });

        resizeObserver.observe(containerRef.current);

        return () => {
            resizeObserver.disconnect();
        };
    }, [map, containerRef, onBoundsChanged, contests, navigate]);


    return <div ref={containerRef} style={{ height: MAP_HEIGHT, width: '100%' }} className="rounded-lg" />;
};

export default ContestMap;
