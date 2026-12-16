(define (problem move_items_to_living_room)
  (:domain robot2)
  (:objects
    robot2 - robot
    robot3 - robot
    robot4 - robot
    snack - object
    kitchen-table - object
    living-room - object
  )
  (:init
    (at robot2 kitchen)
    (snack-ready-on-table)
    (inaction robot2)
    (inaction robot3)
    (inaction robot4)
  )
  (:goal
    (and
      (snack-in-living-room)
    )
  )
)