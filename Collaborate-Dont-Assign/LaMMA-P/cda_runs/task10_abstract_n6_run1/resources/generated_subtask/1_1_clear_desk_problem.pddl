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
    (on-desk clutter_item1)
    (on-desk clutter_item2)
    (inaction robot5)
  )
  (:goal
    (and
      (not-on-desk clutter_item1)
      (not-on-desk clutter_item2)
      (in-storage-space clutter_item1)
      (in-storage-space clutter_item2)
    )
  )
)