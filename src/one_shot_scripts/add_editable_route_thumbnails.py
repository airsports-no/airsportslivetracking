from display.models import EditableRoute

# update_thumbnail leaves a route with nothing located to frame (create_thumbnail returns None) without a thumbnail.
for e in EditableRoute.objects.all():
    e.update_thumbnail()
