(define (problem secure_kitchen_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    cabinet - object
    shelf - object
  )
  (:init
    (at robot1 cabinet)
    (object-open robot1 cabinet)
    (object-open robot1 shelf)
    (not (inaction robot1))
  )
  (:goal
    (and
      (object-close robot1 cabinet)
      (object-close robot1 shelf)
    )
  )
)