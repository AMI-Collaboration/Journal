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
    (inaction robot2)
  )
  (:goal
    (and
      (in-designated-area vase designatedArea)
      (in-designated-area statue designatedArea)
    )
  )
)