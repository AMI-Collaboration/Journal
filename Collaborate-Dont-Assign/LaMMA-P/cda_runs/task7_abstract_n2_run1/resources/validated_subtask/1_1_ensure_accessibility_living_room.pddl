(define (problem ensure_accessibility_living_room)
  (:domain robot2)
  (:objects
    robot2 - robot
    chair - object
    table - object
    pathway - object
    newLocation - object ; Define a new location where objects can be moved
  )
  (:init
    (at robot2 pathway)
    (at-location chair pathway)
    (at-location table pathway)
    (inaction robot2)
  )
  (:goal
    (and
      (not (at-location chair pathway))
      (not (at-location table pathway))
      ; Ensure both objects are moved to a new location, if needed:
      ;(at-location chair newLocation)
      ;(at-location table newLocation)
    )
  )
)