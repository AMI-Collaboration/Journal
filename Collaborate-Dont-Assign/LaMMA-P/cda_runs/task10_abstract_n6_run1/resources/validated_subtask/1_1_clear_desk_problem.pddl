(define (problem clear_desk_problem)
  (:domain robot5)
  (:objects
    robot5 - robot
    desk - object
    clutter_item1 - object
    clutter_item2 - object
    storage_space - object
  )
  (:init
    (at robot5 desk)
    (at-location clutter_item1 desk)
    (at-location clutter_item2 desk)
    ; Assume the robot starts ready for action:
    ; Remove or manage this predicate according to your plan's logic.
    ;(inaction robot5) 
  )
  (:goal
    (and
      (at-location clutter_item1 storage_space)
      (at-location clutter_item2 storage_space)
    )
  )
)