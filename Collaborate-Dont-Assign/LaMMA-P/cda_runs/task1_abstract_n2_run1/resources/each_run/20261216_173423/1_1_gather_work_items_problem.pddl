(define (problem gather_work_items_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    vase - object
    statue - object
    shelf - object
    designatedArea - object
  )
  (:init
    (at robot2 shelf)
    (at-location vase shelf)
    (at-location statue shelf)
  )
  (:goal
    (and
      (at-location vase designatedArea)
      (at-location statue designatedArea)
    )
  )
)